import io
import base64
import xlsxwriter

from odoo import models, fields
from collections import defaultdict
import logging

_logger = logging.getLogger(__name__)


class MoveDivDstagetm(models.Model):
    _inherit = "account.move"

    student_status_in_department = fields.Char(" الطالب في القسم")
    Status = fields.Selection([('status4', 'مؤجل'),('status1','ترقين قيد'),('status2','طالب غير مباشر'),('status3','انسحاب'),('currecnt_student','Current student'),('succeeded','Succeeded'),('failed','Falied'),('transferred_from_us','Transferred From Us'),('graduated','Graduated')], string="Status", store=True, related="partner_id.Status")
    year_of_acceptance_1 = fields.Many2one("techtime_mcc_data.techtime_mcc_data", string="Year of acceptance", store=True, related="partner_id.year_of_acceptance_1")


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

        # Columns: A=Date, B=Due Date, C=Invoices, D=Payments, E=Balance
        sheet.set_column('A:A', 15)  # Date
        sheet.set_column('B:B', 18)  # Due Date  <-- NEW
        sheet.set_column('C:C', 25)  # Invoices
        sheet.set_column('D:D', 25)  # Payments
        sheet.set_column('E:E', 25)  # Balance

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
        # Helper: Due Date from Payment Terms
        # =====================================================
        def get_due_date(inv):
            """
            Return the invoice due date based on its Payment Terms.
            Priority:
            1. invoice_date_due (Odoo's computed due date from payment terms)
            2. Manually compute from invoice_date + payment term lines
            3. Fallback to invoice_date
            """
            # 1. Standard field (automatically computed by Odoo from payment terms)
            due = getattr(inv, 'invoice_date_due', False)
            if due:
                return due

            # 2. Compute from payment term lines if the field is missing
            try:
                term = inv.invoice_payment_term_id
                if term and term.line_ids:
                    base = inv.invoice_date or inv.date
                    # Take the first line's delay (in days)
                    delay = term.line_ids[0].nb_days or 0
                    if base:
                        return base + timedelta(days=delay)
            except Exception:
                pass

            # 3. Fallback
            return inv.invoice_date or inv.date

        # =====================================================
        # FETCH AND MAP DATA
        # =====================================================
        ledger = []
        counted_sale_orders = set()

        # 1. Fetch Invoices
        inv_domain = [('partner_id', '=', partner.id), ('state', '!=', 'cancel')]
        if 'move_type' in self.env['account.move']._fields:
            inv_domain.append(('move_type', '=', 'out_invoice'))
        else:
            inv_domain.append(('type', '=', 'out_invoice'))

        invoices = self.env['account.move'].sudo().search(inv_domain, order='date asc, id asc')

        for inv in invoices:
            inv_date = inv.invoice_date or inv.date
            due_date = get_due_date(inv)
            year_str = get_year_string(inv, inv_date)

            inst_amt = 0.0
            origin = (inv.invoice_origin or '').strip()

            if 'installment_ids' in inv._fields and inv.installment_ids:
                inst_amt = sum(inv.installment_ids.mapped('amount'))
            elif origin:
                origins = [o.strip() for o in origin.split(',')]
                sale_orders = self.env['sale.order'].sudo().search([
                    ('name', 'in', origins),
                    ('partner_id', '=', partner.id)
                ])
                for so in sale_orders:
                    if so.name not in counted_sale_orders:
                        inst_amt += getattr(so, 'installment_amount', 0.0) or 0.0
                        counted_sale_orders.add(so.name)

            ledger.append({
                'date': inv_date,
                'due_date': due_date,          # <-- NEW
                'year': year_str,
                'invoice': inv.amount_total,
                'payment': 0.0,
                'installment_amount': inst_amt,
            })

        # 2. Fetch Payments
        payments = self.env['account.payment'].sudo().search([
            ('partner_id', '=', partner.id),
            ('state', '!=', 'cancelled')
        ], order='payment_date asc')

        for pay in payments:
            pay_date = pay.payment_date or pay.date
            year_str = get_year_string(pay, pay_date)

            ledger.append({
                'date': pay_date,
                'due_date': None,              # <-- NEW: empty for receipts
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

        # =====================================================
        # WRITE TO EXCEL
        # =====================================================
        grand_invoice_total = 0.0
        grand_payment_total = 0.0

        # 1. Fetch all valid years as a DICTIONARY
        year_records = {y.year: y for y in self.env['year.year'].sudo().search([]) if y.year}

        # 2. Combine years from records with years found in the ledger
        all_years = sorted(
            set(year_records.keys()) | set(grouped_data.keys()),
            reverse=True
        )

        for year_str in all_years:
            entries = grouped_data.get(year_str, [])
            if not entries:
                continue

            # Merge across 4 data columns: A..D (Date, Due Date, Invoices, Payments)
            # Keep the balance column separate or include it: merge A..E for title
            sheet.merge_range(row, 0, row, 4, f'السنة الدراسية : {year_str}', title_format)
            row += 1

            sheet.write(row, 0, 'التاريخ', header)
            sheet.write(row, 1, 'تاريخ الاستحقاق', header)   # <-- NEW
            sheet.write(row, 2, 'فواتير (مطلوبة السداد)', header)
            sheet.write(row, 3, 'دفعات (وصولات مسددة)', header)
            sheet.write(row, 4, 'المدور', header)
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
                due_date_str = item['due_date'].strftime('%Y-%m-%d') if item['due_date'] else ''

                sheet.write(row, 0, date_str, normal)
                sheet.write(row, 1, due_date_str, normal)      # <-- NEW
                sheet.write(row, 2, inv_amt if inv_amt > 0 else '', amount_format)
                sheet.write(row, 3, pay_amt if pay_amt > 0 else '', amount_format)
                sheet.write(row, 4, current_balance, amount_format)

                row += 1
                year_invoice_total += inv_amt
                year_payment_total += pay_amt

            # Year Totals
            sheet.write(row, 0, 'المجموع', header)
            sheet.write(row, 1, '', header)                    # <-- NEW (blank due date total)
            sheet.write(row, 2, year_invoice_total, header)
            sheet.write(row, 3, year_payment_total, header)
            sheet.write(row, 4, current_balance, header)
            row += 1

            # Total Installment
            sheet.write(row, 0, 'القسط الكلي', header)
            sheet.write(row, 1, '', header)                    # <-- NEW
            sheet.write(row, 2, year_installment_total, header)
            sheet.write(row, 3, '', header)
            sheet.write(row, 4, '', header)
            row += 2

            grand_invoice_total += year_invoice_total
            grand_payment_total += year_payment_total

        # Grand Balance
        final_balance = grand_invoice_total - grand_payment_total
        sheet.write(row, 0, 'الرصيد النهائي (Balance)', header)
        sheet.write(row, 1, '', header)                        # <-- NEW
        sheet.write(row, 2, final_balance, header)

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