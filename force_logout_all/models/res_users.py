import os
import json
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ResUsers(models.Model):
    _inherit = 'res.users'

    def action_force_logout_all_users(self):
        """Delete ALL session files -> force logout every user."""
        self.ensure_one()

        if not self.env.user.has_group('base.group_system'):
            raise UserError(_('Only system administrators can force logout all users.'))

        session_dir = self._get_session_store_path()
        if not session_dir or not os.path.isdir(session_dir):
            raise UserError(_('Session store path not found: %s') % session_dir)

        deleted = 0
        kept_own = 0
        current_sid = getattr(self.env.context, 'session_id', None)
        # Fallback: get current session sid from request if available
        if not current_sid:
            try:
                from odoo.http import request
                if request and hasattr(request, 'session'):
                    current_sid = request.session.sid
            except Exception:
                current_sid = None

        for root, dirs, files in os.walk(session_dir):
            for fname in files:
                filepath = os.path.join(root, fname)
                # Keep the admin's own session so they don't get kicked out
                if current_sid and fname == current_sid:
                    kept_own += 1
                    continue
                try:
                    os.unlink(filepath)
                    deleted += 1
                except OSError:
                    continue

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('All Sessions Cleared'),
                'message': _(
                    'Deleted %d session file(s) for all users. '
                    'Kept %d session(s) for the current administrator.'
                ) % (deleted, kept_own),
                'type': 'success',
                'sticky': False,
            }
        }

    def _get_session_store_path(self):
        """Return the directory Odoo is using as session store."""
        # 1) Try the live HTTP session store object
        try:
            from odoo.http import root
            store = root.session_store
            if hasattr(store, 'path') and store.path:
                return store.path
        except Exception:
            pass

        # 2) Fall back to config
        try:
            from odoo.tools import config
            return config.get('session_dir') or os.path.expanduser(
                '~/.local/share/Odoo/sessions'
            )
        except Exception:
            return None