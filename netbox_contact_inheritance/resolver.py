from collections import defaultdict
from dataclasses import dataclass

from django.conf import settings
from django.db.models import Q

from core.models import ObjectType
from dcim.models import Device, Location, Rack, Region, Site, SiteGroup
from tenancy.models import Contact, ContactAssignment, ContactGroup, ContactRole
from virtualization.models import Cluster, VirtualMachine

from .rules import DEFAULT_DEPTH, DEPTH_NONE, normalize_depth, pick_nearest, reaches

SUPPORTED_MODELS = (Region, SiteGroup, Site, Location, Rack, Device, VirtualMachine, Cluster)

LEVEL_LABELS = {
    'region': 'Region',
    'sitegroup': 'Site Group',
    'site': 'Site',
    'location': 'Location',
    'rack': 'Rack',
    'device': 'Device',
    'provider': 'Provider',
    'circuit': 'Circuit',
    'manufacturer': 'Manufacturer',
    'cluster': 'Cluster',
    'clustergroup': 'Cluster Group',
}


def plugin_settings():
    cfg = settings.PLUGINS_CONFIG.get('netbox_contact_inheritance', {})
    return {
        'depth_field': cfg.get('depth_field', 'inherit_depth'),
        'default_depth': normalize_depth(cfg.get('default_depth'), DEFAULT_DEPTH),
        'contact_field_roles': cfg.get('contact_field_roles', {}),
    }


def _nested(obj, level):
    # MPTT ancestors come root first; we want nearest first
    if obj is None:
        return []
    return [(level, o) for o in reversed(obj.get_ancestors(include_self=True))]


def _site_chain(site):
    if site is None:
        return []
    return [('site', site), *_nested(site.group, 'sitegroup'), *_nested(site.region, 'region')]


def get_chain(obj):
    """
    Return [(level, object), ...] for obj and every ancestor it inherits contacts from, nearest first.
    """
    if isinstance(obj, Device):
        chain = [('device', obj)]
        if obj.rack:
            chain.append(('rack', obj.rack))
        return chain + _nested(obj.location, 'location') + _site_chain(obj.site)
    if isinstance(obj, VirtualMachine):
        # NetBox fills site from the cluster scope on save
        return [('device', obj)] + _site_chain(obj.site)
    if isinstance(obj, Rack):
        return [('rack', obj)] + _nested(obj.location, 'location') + _site_chain(obj.site)
    if isinstance(obj, Location):
        return _nested(obj, 'location') + _site_chain(obj.site)
    if isinstance(obj, Site):
        return _site_chain(obj)
    if isinstance(obj, SiteGroup):
        return _nested(obj, 'sitegroup')
    if isinstance(obj, Region):
        return _nested(obj, 'region')
    if isinstance(obj, Cluster):
        return [('cluster', obj)]
    raise TypeError(f'Contact inheritance is not supported for {obj._meta.label}')


def _cluster_branch(cluster, distance):
    if cluster is None:
        return []
    branch = [('cluster', cluster, distance)]
    if cluster.group:
        branch.append(('clustergroup', cluster.group, distance + 1))
    return branch


def get_side_chain(obj):
    """
    Return [(level, object, distance), ...] for the side branches obj inherits from: the manufacturer
    of a device, the cluster and cluster group of a device or VM, the cluster group of a cluster.
    """
    if isinstance(obj, Device):
        return [('manufacturer', obj.device_type.manufacturer, 1), *_cluster_branch(obj.cluster, 1)]
    if isinstance(obj, VirtualMachine):
        return _cluster_branch(obj.cluster, 1)
    if isinstance(obj, Cluster):
        return _cluster_branch(obj, 0)[1:]
    return []


def resolve_depth(assignment, cfg=None):
    """
    Return (depth, origin) for an assignment. origin is 'assignment', 'role' or 'default'.
    """
    cfg = cfg or plugin_settings()
    field = cfg['depth_field']
    value = assignment.custom_field_data.get(field)
    if value:
        return normalize_depth(value, cfg['default_depth']), 'assignment'
    if assignment.role and (value := assignment.role.custom_field_data.get(field)):
        return normalize_depth(value, cfg['default_depth']), 'role'
    return cfg['default_depth'], 'default'


@dataclass
class EffectiveContact:
    assignment: ContactAssignment
    source: object
    source_level: str
    distance: int
    inherited: bool
    depth: str
    via: object = None  # device reached over a cable, for circuit terminations
    section: str = None  # circuits only: 'circuit', 'A' or 'Z'
    field: object = None  # custom field the contact comes from; assignment is then unsaved

    @property
    def source_label(self):
        return LEVEL_LABELS[self.source_level]


def _field_values(obj, model, user=None, cfg=None):
    """
    Yield (custom field, role, objects) for each custom field of type object or multiple objects on obj
    that points at model and has a value. The role is the one configured in contact_field_roles for the
    field, else the role whose slug is the field name with - for _ (None if there is no such role).
    """
    from extras.choices import CustomFieldTypeChoices
    from extras.models import CustomField

    cfg = cfg or plugin_settings()
    fields = CustomField.objects.filter(
        object_types=ObjectType.objects.get_for_model(obj),
        related_object_type=ObjectType.objects.get_for_model(model),
        type__in=(CustomFieldTypeChoices.TYPE_OBJECT, CustomFieldTypeChoices.TYPE_MULTIOBJECT),
    )
    for cf in fields:
        value = obj.custom_field_data.get(cf.name)
        ids = value if isinstance(value, list) else [value] if value else []
        if not ids:
            continue
        objects = model.objects.filter(pk__in=ids)
        if user is not None:
            objects = objects.restrict(user, 'view')
        role_slug = cfg['contact_field_roles'].get(cf.name, cf.name.replace('_', '-'))
        yield cf, ContactRole.objects.filter(slug=role_slug).first(), objects


@dataclass
class FieldGroup:
    field: object
    role: object
    group: object
    contact_count: int


def field_groups(obj, user=None, cfg=None):
    """
    Contact groups referenced by custom fields on obj, one entry per group with its number of contacts
    (including subgroups). Shown in the panel as one row each; not part of get_effective_contacts.
    """
    result = []
    for cf, role, groups in _field_values(obj, ContactGroup, user, cfg):
        for group in groups:
            members = Contact.objects.filter(groups__in=group.get_descendants(include_self=True)).distinct()
            result.append(FieldGroup(cf, role, group, members.count()))
    return result


def field_contacts(obj, user=None, cfg=None):
    """
    Contacts referenced by custom fields of type object or multiple objects (related to Contact) on obj,
    as EffectiveContact entries with an unsaved ContactAssignment.
    """
    result = []
    for cf, role, contacts in _field_values(obj, Contact, user, cfg):
        for contact in contacts.prefetch_related('groups'):
            a = ContactAssignment(object_type=ObjectType.objects.get_for_model(obj), object_id=obj.pk,
                                  contact=contact, role=role, priority='')
            result.append(EffectiveContact(a, obj, None, 0, False, DEPTH_NONE, field=cf))
    return result


def get_effective_contacts(obj, user=None):
    """
    Return the EffectiveContact list for obj: its own assignments plus those inherited from ancestors
    whose inherit depth reaches obj's level. Per contact and role only the nearest assignment is kept.

    For a circuit or circuit termination the result is the flat list of its sections (circuit and
    provider, side A, side Z), with `section` and `via` set on each entry.
    """
    from .circuit_contacts import CIRCUIT_MODELS, get_circuit_sections

    if isinstance(obj, CIRCUIT_MODELS):
        return [ec for s in get_circuit_sections(obj, user) for ec in s.items]

    cfg = plugin_settings()
    chain = get_chain(obj)
    target_level = chain[0][0]

    entries = [(level, node, distance) for distance, (level, node) in enumerate(chain)]
    entries += get_side_chain(obj)

    position = {}
    ids_by_type = defaultdict(set)
    for level, node, distance in entries:
        ot = ObjectType.objects.get_for_model(node)
        position[(ot.pk, node.pk)] = (distance, level, node)
        ids_by_type[ot.pk].add(node.pk)

    q = Q()
    for ot_id, ids in ids_by_type.items():
        q |= Q(object_type_id=ot_id, object_id__in=ids)
    qs = ContactAssignment.objects.filter(q).select_related('contact', 'role').prefetch_related('contact__groups')
    if user is not None:
        qs = qs.restrict(user, 'view')

    candidates = []
    for a in qs:
        distance, level, node = position[(a.object_type_id, a.object_id)]
        depth, _ = resolve_depth(a, cfg)
        inherited = distance > 0
        if not reaches(target_level, depth, inherited, source_level=level):
            continue
        candidates.append({
            'contact': a.contact_id,
            'role': a.role_id,
            'distance': distance,
            'priority': a.priority,
            'sort_name': a.contact.name,
            'item': EffectiveContact(a, node, level, distance, inherited, depth),
        })
    for ec in field_contacts(obj, user, cfg):
        ec.source_level = target_level
        candidates.append({
            'contact': ec.assignment.contact_id,
            'role': ec.assignment.role_id,
            'distance': 0,
            'priority': '',
            'sort_name': ec.assignment.contact.name,
            'item': ec,
        })

    return [c['item'] for c in pick_nearest(candidates)]
