import io
import base64
import xlsxwriter

from odoo import models, fields
from collections import defaultdict


from odoo import fields, _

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
        # Helper: resolve a year.year *name string* for a record
        # =====================================================
        def _resolve_year_str(rec, dt):
            # 1. If record has a 'year' relational field and it's set, use it
            try:
                if rec and 'year' in rec._fields and rec.year:
                    return rec.year.year or ''
            except Exception:
                pass
                
            # 2. Otherwise, try to find a year.year record that matches the date's year
            if dt:
                try:
                    # We only have the 'year' string (e.g., '2022-2023'), so we match the start year
                    start_year_str = str(dt.year)
                    y = self.env['year.year'].search([
                        ('year', '=like', start_year_str + '%')
                    ], limit=1)
                    if y:
                        return y.year or ''
                except Exception as e:
                    _logger.error("Error resolving year from date %s: %s", dt, e)
                    
            # 3. Last fallback: calendar year as string
            return str(dt.year) if dt else ''

        # =====================================================
        # FETCH DATA
        # =====================================================
        invoices = self.env['account.move']
        try:
            with self.env.cr.savepoint():
                inv_domain = [('partner_id', '=', partner.id), ('state', '!=', 'cancel')]
                # Odoo 16+: move_type; older: type
                if 'move_type' in self.env['account.move']._fields:
                    inv_domain.append(('move_type', '=', 'out_invoice'))
                else:
                    inv_domain.append(('type', '=', 'out_invoice'))
                invoices = self.env['account.move'].search(
                    inv_domain, order='invoice_date_due asc'
                )
        except Exception as e:
            _logger.exception("Error loading invoices for partner %s: %s", partner.id, e)

        payments = self.env['account.payment']
        try:
            with self.env.cr.savepoint():
                payments = self.env['account.payment'].search([
                    ('partner_id', '=', partner.id),
                    ('state', '!=', 'cancel'),
                ], order='payment_date asc')
        except Exception as e:
            _logger.exception("Error loading payments for partner %s: %s", partner.id, e)

        installment_by_year = defaultdict(float)
        try:
            with self.env.cr.savepoint():
                sale_orders = self.env['sale.order'].search([
                    ('partner_id', '=', partner.id),
                    ('state', '!=', 'cancel'),
                ])
                for sale in sale_orders:
                    if hasattr(sale, 'sale_installment_line_ids'):
                        for inst in sale.sale_installment_line_ids:
                            amt = getattr(inst, 'amount_installment', 0.0) or 0.0
                            pdate = getattr(inst, 'payment_date', False)
                            if amt and pdate:
                                ystr = _resolve_year_str(sale, pdate)
                                if ystr:
                                    installment_by_year[ystr] += amt
        except Exception as e:
            _logger.exception("Error loading installments for partner %s: %s", partner.id, e)

        # =====================================================
        # BUILD LEDGER LINES (year key = STRING)
        # =====================================================
        ledger = []

        for inv in invoices:
            try:
                with self.env.cr.savepoint():
                    inv_data = inv.read(['invoice_date_due', 'amount_total'])[0]
                    inv_date = inv_data.get('invoice_date_due')
                    inv_amount = inv_data.get('amount_total', 0.0) or 0.0

                    year_str = _resolve_year_str(inv, inv_date)

                    origins = [o.strip() for o in (inv.invoice_origin or '').split(',') if o.strip()]
                    sale_orders = self.env['sale.order']
                    if origins:
                        sale_orders = self.env['sale.order'].search([
                            ('name', 'in', origins),
                            ('state', '!=', 'cancel'),
                        ])
                    installment_amount = sum(sale_orders.mapped('installment_amount')) if sale_orders else 0.0

                    ledger.append({
                        'date': inv_date,
                        'year': year_str,  # STRING key
                        'invoice': inv_amount,
                        'payment': 0.0,
                        'installment_amount': installment_amount,
                    })
                    _logger.info("Processed Invoice: %s, Date: %s, Amount: %s, Year: %s",
                                inv.id, inv_date, inv_amount, year_str)
            except Exception as e:
                _logger.exception("Error processing invoice %s: %s", inv.id, e)
                continue

        for pay in payments:
            try:
                with self.env.cr.savepoint():
                    pay_data = pay.read(['payment_date', 'amount'])[0]
                    pay_date = pay_data.get('payment_date')
                    pay_amount = pay_data.get('amount', 0.0) or 0.0

                    year_str = _resolve_year_str(pay, pay_date)

                    ledger.append({
                        'date': pay_date,
                        'year': year_str,  # STRING key
                        'invoice': 0.0,
                        'payment': pay_amount,
                        'installment_amount': 0.0,
                    })
                    _logger.info("Processed Payment: %s, Date: %s, Amount: %s, Year: %s",
                                pay.id, pay_date, pay_amount, year_str)
            except Exception as e:
                _logger.exception("Error processing payment %s: %s", pay.id, e)
                continue

        # Sort lines by date ascending
        ledger.sort(key=lambda x: x['date'] or fields.Date.today())

        # Group by year STRING
        grouped_data = defaultdict(list)
        for item in ledger:
            grouped_data[item['year']].append(item)

        _logger.info("Student: %s | invoices=%d payments=%d ledger=%d grouped_years=%s",
                    partner.name, len(invoices), len(payments), len(ledger), list(grouped_data.keys()))

        # =====================================================
        # WRITE TO EXCEL
        # =====================================================
        grand_invoice_total = 0.0
        grand_payment_total = 0.0

        years = self.env['year.year'].search([], order='year')

        for year in years:
            entries = grouped_data.get(year.year, [])  # STRING lookup
            if not entries:
                continue

            _logger.info("Writing data for Year: %s, Entries: %d", year.year, len(entries))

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

            for item in entries:
                inv_amt = item['invoice']
                pay_amt = item['payment']
                current_balance += (inv_amt - pay_amt)

                date_str = item['date'].strftime('%Y-%m-%d') if item['date'] else ''
                sheet.write(row, 0, date_str, normal)
                sheet.write(row, 1, inv_amt if inv_amt > 0 else '', amount_format)
                sheet.write(row, 2, pay_amt if pay_amt > 0 else '', amount_format)
                sheet.write(row, 3, current_balance, amount_format)

                row += 1
                year_invoice_total += inv_amt
                year_payment_total += pay_amt

            # Year Totals (المجموع)
            sheet.write(row, 0, 'المجموع', header)
            sheet.write(row, 1, year_invoice_total, header)
            sheet.write(row, 2, year_payment_total, header)
            sheet.write(row, 3, current_balance, header)
            row += 1

            # Total Installment for this year (القسط الكلي)
            year_installment_total = installment_by_year.get(year.year, 0.0)
            sheet.write(row, 0, 'القسط الكلي', header)
            sheet.write(row, 1, year_installment_total, header)
            sheet.write(row, 2, '', header)
            sheet.write(row, 3, '', header)
            row += 2

            grand_invoice_total += year_invoice_total
            grand_payment_total += year_payment_total

        # =====================================================
        # GRAND BALANCE (outside the loop)
        # =====================================================
        final_balance = grand_invoice_total - grand_payment_total
        sheet.write(row, 0, 'الرصيد النهائي (Balance)', header)
        sheet.write(row, 1, final_balance, header)

        workbook.close()
        output.seek(0)

        # Save file into wizard fields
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