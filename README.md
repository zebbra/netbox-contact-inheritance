# netbox-contact-inheritance

NetBox plugin that shows contacts inherited from region, site group, site, location and rack on the
objects below them, and from manufacturers, clusters and providers on their devices, VMs and circuits. A facility manager assigned to a region shows up on every site, location and rack
in it, and each entry tells where it is inherited from. You maintain one assignment instead of
thousands.

<img src="docs/effective-contacts-circuit.png" alt="Effective contacts of a circuit: own and provider contacts, then per side the location and the cabled devices" width="460">

Status: **mock / proof of concept**. Read-only, it creates no models, and it uses only native
contact assignments plus one custom field.

## Why

NetBox attaches contacts to single objects. To see the responsible facility manager on a rack or a
device, the contact must be assigned to every rack and device. When that person leaves, every
assignment has to be changed. In practice people end up renaming the contact.

The idea has come up upstream several times, but NetBox does not offer it:

| Issue | Topic | Outcome |
|---|---|---|
| [#13087](https://github.com/netbox-community/netbox/issues/13087) | Inherit contacts from region/location to locations, racks and devices | closed, not planned (stale) |
| [#17050](https://github.com/netbox-community/netbox/issues/17050) | Assign contact groups to objects | closed with a pointer to *Object Owner* (v4.5), which models NetBox users and groups, not contacts with phone and role |
| [#21739](https://github.com/netbox-community/netbox/issues/21739) | Assign a contact group as a contact | rejected: "assign multiple contacts, or create one contact for the team" |
| [#11307](https://github.com/netbox-community/netbox/issues/11307) | Bulk import of contact assignments | done; it eases mass assignment but does not remove it |
| [#23672](https://github.com/netbox-community/netbox/pull/23672) | Bulk add and remove of contacts in bulk edit | merged; same: more assignments, faster |

Related discussions: [#8359](https://github.com/netbox-community/netbox/discussions/8359),
[#9088](https://github.com/netbox-community/netbox/discussions/9088),
[#15064](https://github.com/netbox-community/netbox/discussions/15064).

NetBox itself inherits contacts only inside one nested model: a location's contacts tab includes
those of its parent locations (`ContactsMixin.get_contacts(inherited=True)`). This does not cross
models, so contacts do not pass from a site to a location, from a location to a rack, or from a rack
to a device.

## What it does

<img src="docs/effective-contacts-device.png" alt="Effective contacts on a device" width="460">


- An **All Contacts** panel on site, location, rack, device, virtual machine, cluster and circuit pages.
  It lists the object's own contacts plus the inherited ones, with the object each one comes from. It
  shows as a card on the detail page, as its own tab next to *Contacts*, both, or not at all: the plugin
  setting `display` (`card`, `tab`, `both`, `none`) is the default, and each user can override it under
  *Preferences > Plugins > All Contacts*.
- A **Reach** panel on contact pages: per assignment, how many sites, locations, racks, devices, VMs,
  clusters and circuits below the assigned object inherit it. Each count links to the regular NetBox list filtered to
  exactly those objects. When someone leaves, you see at a glance what depends on them.
- A one-line hint on the native **Contacts** tab: it lists direct assignments only, prefer parent
  objects, and N more contacts are inherited. The link goes to the *All Contacts* tab if it is shown,
  else to the card on the detail page. If the panel is hidden, the hint points to the preferences instead.
- **Circuits:** the panel on circuits shows the circuit's own contacts and those of its provider. Below
  that comes one block per termination side (A, Z) with the contacts of the location or site the
  termination is attached to, plus those of the devices cabled to it. The cable path is traced through
  patch panels, and such entries are marked "via cable". A circuit termination page shows its own
  side. Provider contacts reach the circuits unless their inherit depth is `none`.
- **Manufacturers:** contacts of a manufacturer reach all devices of its device types, e.g. the vendor
  support on every FortiGate. They reach the devices unless their inherit depth is `none`, so an account
  manager with `none` stays on the manufacturer.
- **Clusters:** contacts of a cluster reach its VMs and its host devices; contacts of a cluster group
  reach its clusters, their VMs and hosts. Here too, everything but `none` reaches them.
- **Contacts in custom fields:** a custom field of type object or multiple objects that points at
  *Contact* (e.g. `maintenance_partner` on devices) shows its contacts in *All Contacts* too, as
  "Field" entries on the object itself. They are not inherited. Their role is the one set for the field
  in `contact_field_roles`, else the contact role whose slug is the field name with `-` for `_`
  (`maintenance-partner`). Use this for values that belong to the single object rather than to a level,
  such as the support partner that depends on the purchase batch. A custom field that points at a
  *Contact Group* shows as one row with the group, its description and its number of contacts (linked to
  the contact list); the members are not listed. Groups are not part of `get_effective_contacts`; the
  API returns them under `groups`.
- Each contact shows its contact groups (e.g. its organisation) next to its name.

  **Assignment or custom field?** Use a contact assignment, ideally on a parent object, for
  responsibility that follows the location (facility, technical contact, electrician): one assignment
  covers many objects through inheritance. Use a custom field for a contact that is an attribute of the
  single object and differs between neighbours, such as the support partner that depends on the purchase
  batch. Such a field holds exactly one value per object, is a column in the object list, can be
  filtered and exported, and comes in with the object's CSV import or bulk edit. An assignment per device
  would need a separate import, does not prevent duplicates, and gives none of this. A field has no
  priority and is not inherited, and the *Reach* panel does not count it; to see the devices of a partner,
  filter the device list by the field.
- A read-only API endpoint with the effective contacts of an object:

  ```
  GET /api/plugins/contact-inheritance/effective-contacts/?object_type=dcim.device&object_id=123
  ```

  Each result holds the assignment, the full contact, role, priority, `inherited`, the applied
  `inherit_depth` and the `source` object (type, id, level, distance). For `circuits.circuit` and
  `circuits.circuittermination`, each result also has a `section` (`circuit`, `A`, `Z`) and `via`
  (the cabled device, or null). For contacts from a custom field, `assignment` is null and `field`
  holds the field's name and label.

<img src="docs/reach-contact.png" alt="Reach of a contact" width="760">

### Inheritance path

```
Region (and parents) ─┐
Site Group (and parents) ─┴─ Site ── Location (and parents) ── Rack ── Device
                              └──────────────────────────────────── Virtual Machine

Side branches:  Manufacturer ── Device
                Cluster Group ── Cluster ── Virtual Machine, host Device
                Provider ── Circuit
```

If the same contact has the same role on several levels, only the nearest assignment is shown. The
side branches count as one level up (cluster group two).

### Inherit depth

Not every contact belongs on every device. A facility manager is useful on a building or a room. At a
small site, though, the facility manager may also be the person who restarts the server. How far an
assignment reaches is set with the select custom field `inherit_depth` (`none`, `site`, `location`,
`rack`, `device`):

1. on the **contact assignment**: overrides the role default for this one assignment
2. on the **contact role**: default for all assignments with this role
3. otherwise the plugin setting `default_depth` (default `device`)

Example (as in the dev seed): the role *Facility* defaults to `site`, so the regional facility manager
shows on the sites only. The caretaker of a datacenter gets `location`: building, floors and rooms,
but the racks belong to IT. The electrician of a building gets `rack`. At a small branch site the
caretaker also restarts the server and gets `device`.

The depth levels apply to the location hierarchy. On the side branches (provider, manufacturer, cluster,
cluster group) only `none` matters: any other value reaches the whole branch.

The Circuits column of the reach panel counts circuits for provider assignments only. Virtual circuits
are not supported yet.

`location` covers all nested location levels. "Down to the floor but not the rooms" is not possible.

Direct assignments always show. `none` means "only on the object itself".

| Small site: caretaker with depth `device` | Datacenter room: caretaker with depth `location` |
|---|---|
| <img src="docs/effective-contacts-small-site.png" alt="Small site" width="380"> | <img src="docs/effective-contacts-location.png" alt="Datacenter room" width="380"> |

The panel sits in the right column of the detail page, see the [full device page](docs/device-page.png).

## Install

```
pip install netbox-contact-inheritance
```

```python
PLUGINS = ["netbox_contact_inheritance"]
PLUGINS_CONFIG = {
    "netbox_contact_inheritance": {
        "depth_field": "inherit_depth",  # name of the custom field
        "default_depth": "device",
        "contact_field_roles": {},       # custom field name -> contact role slug, for contacts in custom fields
        "display": "card",               # card, tab, both or none; users can override it in their preferences
    },
}
```

Run `manage.py migrate` (netbox-docker does it on start). The plugin's migration creates the select
custom field `inherit_depth` on *Tenancy > Contact Role* and *Tenancy > Contact Assignment*, with the
choices `none`, `site`, `location`, `rack` and `device`. If a field of that name already exists, it is
kept and only the two object types are added. Uninstalling leaves the field in place.

Requires NetBox 4.6.5 or later.

## Development

```
cd dev
docker compose up -d     # http://localhost:8011, admin / admin, seeded hierarchy and contacts
docker compose exec netbox sh -c "/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/smoke.py"
uvx pytest tests         # inheritance rules, no NetBox needed
```

Code changes need `docker compose up -d --force-recreate netbox`. The seed builds Schweiz › Bern with a
campus (building, floor, room, rack) and a small branch site, a Fortinet manufacturer, a cluster group, a `maintenance_partner` custom field,
plus contacts on several levels. The
smoke test checks the effective contacts per object, the panel, the API and permissions, then rolls
back.
