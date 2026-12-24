{
    'name': 'Trust Deposits in HR Contract',
    'version': '17.0.1.0.0',  # Adjust to your Odoo version
    'summary': 'Adds Trust Deposits field to Employee Contract',
    'category': 'Human Resources/Contracts',
    'depends': ['hr_contract'],
    'data': [
        'views/hr_contract_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}