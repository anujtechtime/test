# -*- coding: utf-8 -*-
#############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2019-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Milind Mohan(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################

import os

import werkzeug
import werkzeug.contrib.sessions
import werkzeug.datastructures
import werkzeug.exceptions
import werkzeug.local
import werkzeug.routing
import werkzeug.wrappers
import werkzeug.wsgi
from odoo.addons.web.controllers import main

import odoo
import odoo.modules.registry
from odoo import SUPERUSER_ID
from odoo import http
from odoo.exceptions import AccessError
from odoo.http import Response
from odoo.http import request
from odoo.service import security
from odoo.tools.translate import _


import os
import logging
import odoo
import werkzeug
from werkzeug.contrib.sessions import FilesystemSessionStore

_logger = logging.getLogger(__name__)



def clear_session_history(u_sid, f_uid=False):
    """ Clear all the user session histories for a particular user """
    path = odoo.tools.config.session_dir
    store = werkzeug.contrib.sessions.FilesystemSessionStore(
        path, session_class=odoo.http.OpenERPSession, renew_missing=True)
    session_fname = store.get_session_filename(u_sid)
    try:
        os.remove(session_fname)
        return True
    except OSError:
        pass
    return False


import os
import json
import logging
import odoo
import werkzeug
from werkzeug.contrib.sessions import FilesystemSessionStore

_logger = logging.getLogger(__name__)


def super_clear_all(user_id=None):
    """
    Clear session files.
    If user_id is given, only delete sessions belonging to that user.
    If user_id is None, delete all session files (original behaviour).
    """
    path = odoo.tools.config.session_dir
    store = FilesystemSessionStore(
        path, session_class=odoo.http.OpenERPSession, renew_missing=True)

    deleted = 0

    for fname in os.listdir(store.path):
        fpath = os.path.join(store.path, fname)
        _logger.info("super_clear_all: file=%s", fname)

        try:
            # ---- no user_id -> delete everything ----
            if user_id is None:
                os.unlink(fpath)
                deleted += 1
                _logger.info("super_clear_all: DELETED (all) %s", fpath)
                continue

            # ---- strip prefix/suffix to get sid ----
            sid = fname.replace('werkzeug_', '').replace('.sess', '')

            # ---- try store.get(sid) ----
            session = store.get(sid)
            _logger.info(
                "super_clear_all: sid=%s store.get=%r uid=%r target=%r",
                sid,
                bool(session),
                session.get('uid') if session else None,
                user_id,
            )

            matched = False

            # primary check via session object
            if session and session.get('uid') == user_id:
                matched = True

            # fallback: read the raw JSON file
            if not matched:
                try:
                    with open(fpath, 'r') as f:
                        data = json.load(f)
                    raw_uid = data.get('uid')
                    _logger.info(
                        "super_clear_all: json fallback fname=%s raw_uid=%r target=%r",
                        fname, raw_uid, user_id,
                    )
                    if raw_uid == user_id:
                        matched = True
                except Exception as e:
                    _logger.debug(
                        "super_clear_all: json read failed %s: %s", fpath, e
                    )

            if matched:
                os.unlink(fpath)
                deleted += 1
                _logger.info(
                    "super_clear_all: DELETED uid=%s file=%s", user_id, fpath
                )

        except Exception:
            _logger.debug(
                "super_clear_all: skip %s", fpath, exc_info=True
            )
            continue

    _logger.info(
        "super_clear_all: done user_id=%r deleted=%s", user_id, deleted
    )
    return deleted
# def super_clear_all():
#     """ Clear all the user session histories """
#     path = odoo.tools.config.session_dir
#     store = werkzeug.contrib.sessions.FilesystemSessionStore(
#         path, session_class=odoo.http.OpenERPSession, renew_missing=True)
#     for fname in os.listdir(store.path):
#         path = os.path.join(store.path, fname)
#         try:
#             os.unlink(path)
#         except OSError:
#             pass
#     return True


class Session(main.Session):
    @http.route('/web/session/logout', type='http', auth="none")
    def logout(self, redirect='/web'):
        user = request.env['res.users'].with_user(1).search(
            [('id', '=', request.session.uid)])
        # clear user session
        user._clear_session()
        request.session.logout(keep_db=True)
        return werkzeug.utils.redirect(redirect, 303)

    @http.route('/super/logout_user/<int:user_id>', type='http', auth="none")
    def super_logout_user(self, user_id, redirect='/web', **kwargs):
        user = request.env['res.users'].with_user(1).browse(user_id)
        if user.exists():
            super_clear_all(user_id)   # removes this user's .sess files

            user.sudo().write({'sid': False, 'status' : 'blocked', 'logged_in' : False})
        return werkzeug.utils.redirect(redirect, 303)
    
    # @http.route('/clear_all_sessions', type='http', auth="none")
    # def logout_all(self, redirect='/web', f_uid=False):
    #     """ Log out from all the sessions of the current user """
    #     if f_uid:
    #         user = request.env['res.users'].with_user(1).browse(int(f_uid))
    #         if user:
    #             # clear session session file for the user
    #             session_cleared = clear_session_history(user.sid, f_uid)
    #             if session_cleared:
    #                 # clear user session
    #                 user._clear_session()
    #     request.session.logout(keep_db=True)
    #     return werkzeug.utils.redirect(redirect, 303)

    @http.route('/super/logout_all', type='http', auth="none")
    def super_logout_all(self, redirect='/web'):
        """ Log out from all the sessions of all the users """
        users = request.env['res.users'].with_user(1).search([])
        for user in users:
            # clear session session file for the user
            session_cleared = super_clear_all()
            if session_cleared:
                # clear user session
                user._clear_session()
        # request.session.logout(keep_db=True)
        return werkzeug.utils.redirect(redirect, 303)

    @http.route('/super/logout_users', type='http', auth="user")
    def super_logout_users(self, redirect='/web', user_ids=None, **kwargs):
        if not request.env.user.has_group('base.group_system'):
            raise werkzeug.exceptions.Forbidden()

        Users = request.env['res.users'].with_user(1)
        count = 0

        if user_ids:
            # accept "121,107,98" or repeated ?user_ids=121&user_ids=107
            if isinstance(user_ids, str):
                ids = [x.strip() for x in user_ids.split(',') if x.strip()]
            else:
                ids = user_ids  # list from repeated params

            for raw in ids:
                try:
                    uid = int(raw)
                except (TypeError, ValueError):
                    continue
                user = Users.browse(uid)
                if user.exists():
                    super_clear_all(uid)
                    user.sudo().write({'sid': False, 'status' : 'blocked', 'logged_in' : False})
                    count += 1

        _logger.info("super_logout_users: cleared %s users", count)
        return werkzeug.utils.redirect(redirect, 303)
# class Home(main.Home):

    # @http.route('/web/login', type='http', auth="none")
    # def web_login(self, redirect=None, **kw):
    #     main.ensure_db()
    #     request.params['login_success'] = False
    #     if request.httprequest.method == 'GET' and redirect and request.session.uid:
    #         return http.redirect_with_hash(redirect)

    #     if not request.uid:
    #         request.uid = odoo.SUPERUSER_ID

    #     values = request.params.copy()
    #     try:
    #         values['databases'] = http.db_list()
    #     except odoo.exceptions.AccessDenied:
    #         values['databases'] = None

    #     if request.httprequest.method == 'POST':
    #         old_uid = request.uid
    #         try:
    #             uid = request.session.authenticate(request.session.db,
    #                                                request.params['login'],
    #                                                request.params['password'])
    #             request.params['login_success'] = True
    #             return http.redirect_with_hash(
    #                 self._login_redirect(uid, redirect=redirect))
    #         except odoo.exceptions.AccessDenied as e:
    #             failed_uid = request.uid
    #             request.uid = old_uid
    #             if e.args == odoo.exceptions.AccessDenied().args:
    #                 values['error'] = _("Wrong login/password")
    #             elif e.args[0] == "already_logged_in":
    #                 values['error'] = "User already logged in. Log out from " \
    #                                   "other devices and try again."
    #                 values['logout_all'] = True
    #                 values[
    #                     'failed_uid'] = failed_uid if failed_uid != SUPERUSER_ID else False
    #             else:
    #                 values['error'] = e.args[0]
    #     else:
    #         if 'error' in request.params and request.params.get(
    #                 'error') == 'access':
    #             values['error'] = _('Only employee can access this database. '
    #                                 'Please contact the administrator.')

    #     if 'login' not in values and request.session.get('auth_login'):
    #         values['login'] = request.session.get('auth_login')

    #     if not odoo.tools.config['list_db']:
    #         values['disable_database_manager'] = True

    #     response = request.render('web.login', values)
    #     response.headers['X-Frame-Options'] = 'DENY'
    #     return response


# class RootExt(odoo.http.Root):

#     def get_response(self, httprequest, result, explicit_session):
#         if isinstance(result, Response) and result.is_qweb:
#             try:
#                 result.flatten()
#             except Exception as e:
#                 if request.db:
#                     result = request.registry['ir.http']._handle_exception(e)
#                 else:
#                     raise

#         if isinstance(result, (bytes, str)):
#             response = Response(result, mimetype='text/html')
#         else:
#             response = result

#         save_session = (not request.endpoint) or request.endpoint.routing.get(
#             'save_session', True)
#         if not save_session:
#             return response

#         if httprequest.session.should_save:
#             if httprequest.session.rotate:
#                 self.session_store.delete(httprequest.session)
#                 httprequest.session.sid = self.session_store.generate_key()
#                 if httprequest.session.uid:
#                     httprequest.session.session_token = security.compute_session_token(
#                         httprequest.session, request.env)
#                 httprequest.session.modified = True
#             self.session_store.save(httprequest.session)
#         # We must not set the cookie if the session id was specified using a http header or a GET parameter.
#         # There are two reasons to this:
#         # - When using one of those two means we consider that we are overriding the cookie, which means creating a new
#         #   session on top of an already existing session and we don't want to create a mess with the 'normal' session
#         #   (the one using the cookie). That is a special feature of the Session Javascript class.
#         # - It could allow session fixation attacks.
#         if not explicit_session and hasattr(response, 'set_cookie'):
#             response.set_cookie('session_id', httprequest.session.sid,
#                                 max_age=60 * 60, httponly=True)

#         return response


# root = RootExt()
# odoo.http.Root.get_response = root.get_response
