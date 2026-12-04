from users.preferences import UserPreference

preferences = {
    'display': UserPreference(
        label='All Contacts',
        choices=(
            ('', 'Default'),
            ('card', 'Card on the detail page'),
            ('tab', 'Own tab'),
            ('both', 'Card and tab'),
            ('none', 'Hidden'),
        ),
        default='',
        description='Where to show the contacts of an object including inherited ones',
    ),
}
