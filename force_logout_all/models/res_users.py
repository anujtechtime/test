import os
import json
import re
from odoo import models, api, _
from odoo.exceptions import UserError

# Odoo session files are hex-named (sha1) with no extension, e.g.
#   'b1a2c3...' (40-42 chars). This keeps us from touching other files.
_SESSION_FILE_RE = re.compile(r'^[0-9a-f]{32,64}$')


class ResUsers(models.Model):
    _inherit = 'res.users'

    # ---------- Public actions ----------

    def action_force_logout_sessions(self):
        """Form button: force logout the current record's sessions."""
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise UserError(_('Only system administrators can force logout sessions.'))
        deleted = self._force_logout_sessions_for_users([self.id])
        return self._notify(
            _('Sessions Cleared'),
            _('Removed %d session(s) for user "%s".') % (deleted, self.name),
        )

    def action_force_logout_sessions_multi(self):
        """List-view action: force logout all selected users."""
        if not self.env.user.has_group('base.group_system'):
            raise UserError(_('Only system administrators can force logout sessions.'))

        uids = self.ids
        if not uids:
            raise UserError(_('No users selected.'))

        if self.env.uid in uids:
            uids = [u for u in uids if u != self.env.uid]
            if not uids:
                raise UserError(_('You cannot force-logout only yourself from the list view.'))

        deleted = self._force_logout_sessions_for_users(uids)
        names = ', '.join(self.browse(uids).mapped('name'))
        return self._notify(
            _('Sessions Cleared'),
            _('Removed %d session(s) for: %s.') % (deleted, names),
        )

    # ---------- Core logic ----------

    @api.model
    def _force_logout_sessions_for_users(self, uids):
        """Delete every session file belonging to the given user ids.
        Returns the number of deleted session files."""
        if not uids:
            return 0

        session_dir = self._get_session_store_path()
        if not session_dir or not os.path.isdir(session_dir):
            raise UserError(_('Session store path not found: %s') % session_dir)

        target_uids = set(uids)
        deleted = 0

        for root, _dirs, files in os.walk(session_dir):
            for fname in files:
                # Only consider actual session files (hex name, no extension)
                if not _SESSION_FILE_RE.match(fname):
                    continue

                filepath = os.path.join(root, fname)
                data = self._safe_read_session(filepath)
                if data is None:
                    continue

                if data.get('uid') in target_uids:
                    try:
                        os.unlink(filepath)
                        deleted += 1
                    except OSError:
                        continue

        return deleted

    @api.model
    def _safe_read_session(self, filepath):
        """Read a session file without ever raising on bad/binary content.
        Returns dict or None."""
        try:
            with open(filepath, 'rb') as f:      # binary mode -> no decode error
                raw = f.read()
        except OSError:
            return None

        # Some stores write JSON as text; some may serialize differently.
        try:
            decoded = raw.decode('utf-8')
        except UnicodeDecodeError:
            return None                          # binary -> not a JSON session

        try:
            data = json.loads(decoded)
        except (ValueError, TypeError):
            return None                          # not JSON -> skip

        return data if isinstance(data, dict) else None

    @api.model
    def _get_session_store_path(self):
        """Return the directory Odoo uses as the filesystem session store."""
        try:
            from odoo.http import root
            store = root.session_store
            if hasattr(store, 'path') and store.path:
                return store.path
        except Exception:
            pass

        try:
            from odoo.tools import config
            return config.get('session_dir') or os.path.expanduser(
                '~/.local/share/Odoo/sessions'
            )
        except Exception:
            return None

    # ---------- Helpers ----------

    @api.model
    def _notify(self, title, message, ntype='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title,
                'message': message,
                'type': ntype,
                'sticky': False,
            },
        }