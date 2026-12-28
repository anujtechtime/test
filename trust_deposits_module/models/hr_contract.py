from odoo import models, fields

class HrContract(models.Model):
    _inherit = 'hr.contract'

    trust_deposits = fields.Float(
        string='Trust Deposits (الأمانات)',
        default=0.00,
        help='Deducted from net salary each payroll cycle as long as non-zero.'
    )