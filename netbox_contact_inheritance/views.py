"""
The All Contacts tab: the same content as the card, registered on every model with the panel.
Visible depending on the display setting and the user's preference (see display.py).
"""
from circuits.models import Circuit
from dcim.models import Device, Location, Rack, Site
from netbox.views import generic
from utilities.views import ViewTab, register_model_view
from virtualization.models import Cluster, VirtualMachine

from .circuit_contacts import get_circuit_sections
from .display import show_tab
from .resolver import field_groups, get_effective_contacts

TAB_MODELS = (Site, Location, Rack, Device, VirtualMachine, Cluster, Circuit)


def panel_context(obj, user):
    if isinstance(obj, Circuit):
        sections = get_circuit_sections(obj, user)
        return {
            'panel_template': 'netbox_contact_inheritance/circuit_contacts.html',
            'title': 'All Contacts',
            'sections': sections,
            'show_section_headers': len(sections) > 1 or bool(sections[0].termination),
        }
    return {
        'panel_template': 'netbox_contact_inheritance/effective_contacts.html',
        'title': 'All Contacts',
        'effective_contacts': get_effective_contacts(obj, user),
        'field_groups': field_groups(obj, user),
    }


def _register(model):
    class AllContactsView(generic.ObjectView):
        queryset = model.objects.all()
        template_name = 'netbox_contact_inheritance/all_contacts_tab.html'
        tab = ViewTab(
            label='All Contacts',
            visible=lambda instance: show_tab(),
            permission='tenancy.view_contactassignment',
            weight=5010,
        )

        def get_extra_context(self, request, instance):
            return panel_context(instance, request.user)

    AllContactsView.__name__ = f'{model.__name__}AllContactsView'
    register_model_view(model, 'all_contacts', path='all-contacts')(AllContactsView)


for _model in TAB_MODELS:
    _register(_model)
