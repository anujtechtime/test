import io
import base64
import xlsxwriter

from odoo import models, fields
from collections import defaultdict
import logging

_logger = logging.getLogger(__name__)

class AccountStatementWizard(models.TransientModel):
    _name = 'account.statement.wizard'
    _description = 'Account Statement Wizard'

    partner_id = fields.Many2one(
        'res.partner',
        string='Student',
        required=True
    )

    file_data = fields.Binary()
    file_name = fields.Char()

    def action_print_report(self):
        return self.env.ref('student_account_statement.action_report_account_statement').report_action(self)


    def action_export_excel(self):
        self.ensure_one()

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Account Statement')

        # =========================
        # Formats
        # =========================
        header = workbook.add_format({'bold': True, 'border': 1, 'align': 'center', 'bg_color': '#D9EAD3'})
        title_format = workbook.add_format({'bold': True, 'font_size': 12, 'align': 'right', 'bg_color': '#FCE4D6'})
        normal = workbook.add_format({'border': 1, 'align': 'center'})
        normal_right = workbook.add_format({'border': 1, 'align': 'right'})
        amount_format = workbook.add_format({'border': 1, 'num_format': '#,##0.00', 'align': 'center'})

        partner = self.partner_id

        sheet.set_column('A:A', 15)  # Date
        sheet.set_column('B:B', 25)  # Invoices
        sheet.set_column('C:C', 25)  # Payments
        sheet.set_column('D:D', 25)  # Balance
        sheet.set_column('E:E', 25)  # Installment

        row = 0

        # =========================
        # Student Info
        # =========================
        sheet.write(row, 0, 'Student Name:', header)
        sheet.write(row, 1, partner.name or '', normal_right)
        row += 1

        sheet.write(row, 0, 'Department:', header)
        dept = partner.department.department if hasattr(partner, 'department') and partner.department else ''
        sheet.write(row, 1, dept, normal_right)
        row += 3

        # =====================================================
        # Helper: Robust Year Resolver
        # =====================================================
        def get_year_string(record, date_obj=None):
            if record and 'year' in record._fields and record.year:
                return record.year.year or ''
            
            if date_obj:
                try:
                    year_str = str(date_obj.year)
                    y = self.env['year.year'].search([('year', '=like', year_str + '%')], limit=1)
                    if y:
                        return y.year or ''
                except Exception:
                    pass
            
            return str(date_obj.year) if date_obj else ''

        # =====================================================
        # FETCH AND MAP DATA
        # =====================================================
        ledger = []

        # 1. Fetch Invoices (Posted, Draft, Paid - Everything except Cancelled)
        inv_domain = [('partner_id', '=', partner.id), ('state', '!=', 'cancel')]
        if 'move_type' in self.env['account.move']._fields:
            inv_domain.append(('move_type', '=', 'out_invoice'))
        else:
            inv_domain.append(('type', '=', 'out_invoice'))
            
        invoices = self.env['account.move'].sudo().search(inv_domain, order='date asc')

        for inv in invoices:
            inv_date = inv.invoice_date or inv.date
            year_str = get_year_string(inv, inv_date)
            
            # --- FIX: Get installment safely ---
            inst_amt = 0.0
            
            # First, check if the invoice has the custom 'installment' tab relation
            # (This is the tab visible in your screenshot)
            if 'installment_ids' in inv._fields:
                inst_amt = sum(inv.installment_ids.mapped('amount'))
            elif 'sale_installment_line_ids' in inv._fields:
                inst_amt = sum(inv.sale_installment_line_ids.mapped('amount_installment'))
            else:
                # Fallback: Look up the Sale Order by Source Document (invoice_origin)
                origin = (inv.invoice_origin or '').strip()
                if origin:
                    # Split in case there are multiple SOs
                    origins = [o.strip() for o in origin.split(',')]
                    sale_orders = self.env['sale.order'].sudo().search([
                        ('name', 'in', origins),
                        ('partner_id', '=', partner.id)
                    ])
                    if sale_orders:
                        inst_amt = sum(sale_orders.mapped('installment_amount'))

            # Debugging log for this specific invoice
            _logger.info("INV %s | Year: %s | Total: %s | Origin: %s | Installment: %s", 
                        inv.name, year_str, inv.amount_total, inv.invoice_origin, inst_amt)

            ledger.append({
                'date': inv_date,
                'year': year_str,
                'invoice': inv.amount_total,
                'payment': 0.0,
                'installment_amount': inst_amt,
            })

        # 2. Fetch Payments
        payments = self.env['account.payment'].sudo().search([
            ('partner_id', '=', partner.id),
            ('state', '!=', 'cancel')
        ], order='payment_date asc')

        for pay in payments:
            pay_date = pay.payment_date or pay.date
            year_str = get_year_string(pay, pay_date)
            
            ledger.append({
                'date': pay_date,
                'year': year_str,
                'invoice': 0.0,
                'payment': pay.amount,
                'installment_amount': 0.0,
            })

        # Sort lines by date ascending
        ledger.sort(key=lambda x: x['date'] or fields.Date.today())

        # Group by year STRING
        grouped_data = defaultdict(list)
        for item in ledger:
            grouped_data[item['year']].append(item)

        _logger.info("--- MAPPED LEDGER FOR %s: %d lines across years: %s ---", 
                    partner.name, len(ledger), list(grouped_data.keys()))

        # =====================================================
        # WRITE TO EXCEL
        # =====================================================
        grand_invoice_total = 0.0
        grand_payment_total = 0.0

        years = self.env['year.year'].sudo().search([], order='year')
        existing_year_names = years.mapped('year')
        extra_years = [y for y in grouped_data.keys() if y and y not in existing_year_names]

        # Process standard years
        for year in years:
            entries = grouped_data.get(year.year, [])
            if not entries:
                continue

            sheet.merge_range(row, 0, row, 3, f'السنة الدراسية : {year.year}', title_format)
            row += 1

            sheet.write(row, 0, 'التاريخ', header)
            sheet.write(row, 1, 'فواتير (مطلوبة السداد)', header)
            sheet.write(row, 2, 'دفعات (وصولات مسددة)', header)
            sheet.write(row, 3, 'المدور', header)
            row += 1

            year_invoice_total = 0.0
            year_payment_total = 0.0
            current_balance = 0.0
            year_installment_total = 0.0

            for item in entries:
                inv_amt = item['invoice']
                pay_amt = item['payment']
                inst_amt = item['installment_amount']
                
                current_balance += (inv_amt - pay_amt)
                year_installment_total += inst_amt

                date_str = item['date'].strftime('%Y-%m-%d') if item['date'] else ''
                sheet.write(row, 0, date_str, normal)
                sheet.write(row, 1, inv_amt if inv_amt > 0 else '', amount_format)
                sheet.write(row, 2, pay_amt if pay_amt > 0 else '', amount_format)
                sheet.write(row, 3, current_balance, amount_format)

                row += 1
                year_invoice_total += inv_amt
                year_payment_total += pay_amt

            # Year Totals
            sheet.write(row, 0, 'المجموع', header)
            sheet.write(row, 1, year_invoice_total, header)
            sheet.write(row, 2, year_payment_total, header)
            sheet.write(row, 3, current_balance, header)
            row += 1

            # Total Installment
            sheet.write(row, 0, 'القسط الكلي', header)
            sheet.write(row, 1, year_installment_total, header)
            sheet.write(row, 2, '', header)
            sheet.write(row, 3, '', header)
            row += 2

            grand_invoice_total += year_invoice_total
            grand_payment_total += year_payment_total

        # Grand Balance
        final_balance = grand_invoice_total - grand_payment_total
        sheet.write(row, 0, 'الرصيد النهائي (Balance)', header)
        sheet.write(row, 1, final_balance, header)

        workbook.close()
        output.seek(0)

        # Save file
        try:
            with self.env.cr.savepoint():
                self.file_name = 'Account_Statement.xlsx'
                self.file_data = base64.b64encode(output.read())
        except Exception as e:
            _logger.exception("Error saving file to wizard: %s", e)

        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=%s&id=%s&field=file_data&download=true&filename=%s'
                % (self._name, self.id, self.file_name),
            'target': 'self',
        }