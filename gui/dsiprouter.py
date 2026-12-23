#!/opt/dsiprouter/venv/bin/python

# make sure the generated source files are imported instead of the template ones
import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

# all of our standard and project file imports
import os, json, urllib.parse, glob, datetime, csv, logging, signal, bjoern, secrets, time, requests, socket
import importlib.util
from ansi2html import Ansi2HTMLConverter
from copy import copy
from functools import wraps
from importlib import reload
from flask import Flask, render_template, request, redirect, flash, session, url_for, send_from_directory, Blueprint, Response
from flask_wtf.csrf import CSRFProtect
from itsdangerous import URLSafeTimedSerializer
from pygtail import Pygtail
from sqlalchemy import exc as sql_exceptions, Integer, or_
from sqlalchemy.orm import load_only
from sqlalchemy.sql import text, func, select
from sqlalchemy.orm.session import close_all_sessions
from werkzeug import exceptions as http_exceptions
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
from sysloginit import initSyslogLogger
from shared import updateConfig, getCustomRoutes, debugException, debugEndpoint, \
    stripDictVals, strFieldsToDict, dictToStrFields, allowed_file, showError, IO, objToDict, StatusCodes
from util.networking import safeUriToHost, safeFormatSipUri, safeStripPort
from database import DummySession, createSessionObjects, startSession, settingsTableToDict, \
    DB_ENGINE_NAME, SESSION_LOADER_NAME, settingsToTableFormat, getDsipSettingsTableAsDict, \
    Gateways, Address, InboundMapping, OutboundRoutes, Subscribers, dSIPLCR, UAC, GatewayGroups, \
    Domain, DomainAttrs, dSIPMultiDomainMapping, dSIPHardFwd, dSIPFailFwd, updateDsipSettingsTable, \
    Dispatcher, DsipGwgroup2LB, dSIPUser
from modules.numbers.db.dsip_number import dSIPNumber
from modules import flowroute
from modules.domain.domain_routes import domains
from modules.api.api_routes import api
from modules.api.carriergroups.routes import carriergroups, addCarrierGroups
from modules.api.carriergroups.functions import addUpdateCarriers, displayCarrierGroups, displayCarriers
from modules.api.kamailio.functions import reloadKamailio
from modules.api.licensemanager.classes import WoocommerceError
from modules.api.licensemanager.functions import bindLicensesToMachine, getLicenseStatus, getLicenseWarnings, \
    loadStoredLicenses, recordLicenses
from modules.api.licensemanager.routes import license_manager
from modules.api.outboundroutes.routes import outboundroutes
from modules.api.auth.routes import user
from modules.api.auth.functions import getUserRoles
from modules.numbers import numbers
from util.security import Credentials, urandomChars, AES_CTR
from util.ipc import SETTINGS_SHMEM_NAME, STATE_SHMEM_NAME, createSharedMemoryDict, getSharedMemoryDict
from util.parse_json import CreateEncoder
from util.persistence import updatePersistentState, setPersistentState
from util.sysrequests import UPGRADE_LOG, fileRequest, isRequestOngoing, getUpgradeExitCode
from modules.upgrade import UpdateUtils, ReleaseLookupPending
import settings

# TODO: unit testing per component
# TODO: many of these routes could use some updating...
#       possibly look into this as well when reworking the architecture for API
# TODO: do license checks on login and store in session variables
#       this alleviates the extra requests and can be updated easily
#       marked for implementation in v0.80
# TODO: move settings to read/write from shared memory instead of using module replacement
#       marked for implementation in v0.80
# TODO: go through templates/routes and replace redundant references to settings/globals
#       they are both injected on every request via the context processor
# TODO: remove references to "ipc.sock" / DSIP_IPC_SOCK
#       we moved to shared memory instead of domain sockets for sharing state across processes

# module constants
# position of the upgrade page in the upgrade log, the log itself is written by the handler of the upgrade request
UPGRADE_OFFSET = f'{settings.BACKUP_FOLDER}/upgrade.log.offset'

# module variables
app = Flask(__name__, static_folder="./static", static_url_path="/static")
if settings.DEBUG:
    app.config['EXPLAIN_TEMPLATE_LOADING'] = True
app.logger.setLevel(logging.INFO)
app.register_blueprint(domains)
app.register_blueprint(api)
app.register_blueprint(carriergroups)
app.register_blueprint(user)
app.register_blueprint(license_manager)
app.register_blueprint(outboundroutes)
app.register_blueprint(Blueprint('docs', 'docs', static_url_path='/docs', static_folder=settings.DSIP_DOCS_DIR))
csrf = CSRFProtect(app)
csrf.exempt(api)
csrf.exempt(carriergroups)
csrf.exempt(user)
csrf.exempt(license_manager)
csrf.exempt(outboundroutes)

numbers_api = flowroute.Numbers()
ansi_converter = Ansi2HTMLConverter(inline=True)
auth_modules = []
dynamicModules = {}


def _sync_number_status_from_inbound_route(db, did, gwlist):
    normalized_did = did.lstrip('+') if did else ''
    if not normalized_did:
        return

    number = db.query(dSIPNumber).filter(
        or_(
            dSIPNumber.did == normalized_did,
            dSIPNumber.did == '+' + normalized_did,
        )
    ).first()

    if number is not None:
        number.status = 'assigned' if gwlist else 'available'

# Load Dynamic Modules - Module v2 Architecture
for custom_module in glob.glob(f"{settings.DSIP_PROJECT_DIR}/gui/modules/*"):
    if os.path.exists(f"{custom_module}/__init__.py"):
        module_path = f"modules." + os.path.basename(custom_module)
        try:
            print(f"Trying to Load module: {module_path}")
            module = importlib.import_module(module_path)
            # Only v2 have an init_module function
            if hasattr(module, 'init_module'):
                module.init_module(app, csrf, settings)
                print(f"Module loaded: {module.description}")
                module_details = {}
                module_details['menu_name'] = module.menu_name
                module_details['menu_icon'] = module.menu_icon
                dynamicModules[module.name] = module_details
            else:
                print(f"Module is NOT v2, will load statically: {module_path}")
        except Exception as e:
            print(f"Failed to load module: {module_path} - {str(e)}")






@app.before_first_request
def before_first_request():
    # replace werkzeug and sqlalchemy loggers
    log_handler = initSyslogLogger()
    replaceAppLoggers(log_handler)


@app.before_request
def before_request():
    # set the session lifetime to gui inactive timeout
    # if we are in debug mode force it to last for entire day
    session.permanent = True
    if settings.DEBUG:
        app.permanent_session_lifetime = datetime.timedelta(days=1)
    else:
        app.permanent_session_lifetime = datetime.timedelta(minutes=settings.GUI_INACTIVE_TIMEOUT)
    session.modified = True


# DEPRECATED: overridden by csrf.exempt(api), need to revist this, marked for review in v0.80
@api.before_request
def api_before_request():
    # for ua to api w/ api token disable csrf
    # we only want csrf checks on service to service requests
    if 'Authorization' not in request.headers:
        csrf.protect()


@app.route('/')
def index():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)
        else:
            action = request.args.get('action')
            return render_template('dashboard.html', show_add_onload=action, version=settings.VERSION)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/error')
def displayError():
    type = request.args.get("type", "")
    code = int(request.args.get("code", StatusCodes.HTTP_INTERNAL_SERVER_ERROR))
    msg = request.args.get("msg", None)
    return showError(type, code, msg)


def has_permissions(required_groups):
    """
    Check whether the session user has one of the given roles.

    :param required_groups:     list of role names to check for
    :type required_groups:      list
    :return:                    whether the session user has one of the roles
    :rtype:                     bool
    """
    return bool(set(session.get('user_groups', []) or []).intersection(required_groups))


def require_permissions(required_groups):
    """
    Deny access to a route unless the session user has one of the given roles.

    :param required_groups:     list of role names that may access the route
    :type required_groups:      list
    :return:                    decorated route handler
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if not session.get('logged_in'):
                return render_template('index.html', version=settings.VERSION)
            if not has_permissions(required_groups):
                flash('You do not have permission to access this page')
                return redirect(url_for('index'))
            return func(*args, **kwargs)
        return wrapper
    return decorator


@app.route('/backupandrestore')
@require_permissions(['dsip_admin'])
def backupandrestore():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)
        else:
            action = request.args.get('action')
            return render_template('backupandrestore.html', show_add_onload=action, version=settings.VERSION)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex, log_ex=False, print_ex=True, showstack=False)
        error = "server"
        return showError(type=error)


@app.route('/settings')
@require_permissions(['dsip_admin', 'dsip_engineer'])
def ui_settings():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        action = request.args.get('action')
        return render_template('settings.html', show_add_onload=action, version=settings.VERSION)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex, log_ex=False, print_ex=True, showstack=False)
        error = "server"
        return showError(type=error)


@app.route('/certificates')
@require_permissions(['dsip_admin', 'dsip_engineer'])
def certificates():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)
        else:
            action = request.args.get('action')
            return render_template('certificates.html', show_add_onload=action, version=settings.VERSION)


    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex, log_ex=False, print_ex=True, showstack=False)
        error = "server"
        return showError(type=error)


@app.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(app.root_path, 'static'),
        'favicon.ico', mimetype='image/vnd.microsoft.icon')


@app.context_processor
def inject_login_nextpage():
    nextpage = request.full_path
    if nextpage.endswith('?'):
        nextpage = nextpage[:-1]

    return {
        'nextpage': nextpage,
    }


def _sanitize_nextpage(nextpage):
    if isinstance(nextpage, str) and nextpage.startswith('/'):
        parsed = urllib.parse.urlsplit(nextpage)
        if not parsed.scheme and not parsed.netloc:
            return nextpage

    return url_for('index')


@app.route('/login', methods=['GET', 'POST'])
def login():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        # redirect GET requests to index
        if request.method == 'GET':
            return redirect(url_for('index'))

        form = stripDictVals(request.form.to_dict())
        if 'username' not in form or 'password' not in form:
            raise http_exceptions.BadRequest('Username and Password are required')
        elif not isinstance(form['username'], str) or not isinstance(form['password'], str):
            raise http_exceptions.BadRequest('Username or Password is malformed')

        # Get Environment Variables if in debug mode
        # This is the only case we allow plain text password comparison
        if settings.DEBUG:
            settings.DSIP_USERNAME = os.getenv('DSIP_USERNAME', settings.DSIP_USERNAME)
            settings.DSIP_PASSWORD = os.getenv('DSIP_PASSWORD', settings.DSIP_PASSWORD)

        # if username valid, hash password and compare with stored password
        if form['username'] == settings.DSIP_USERNAME:
            if isinstance(settings.DSIP_PASSWORD, bytes):
                pwcheck = Credentials.hashCreds(form['password'], settings.DSIP_PASSWORD[-(Credentials.SALT_LEN * 2):])
            else:
                pwcheck = form['password']

            if secrets.compare_digest(pwcheck, settings.DSIP_PASSWORD):
                session['logged_in'] = True
                session['username'] = form['username']
                session['user_groups'] = ['dsip_admin']
                return redirect(_sanitize_nextpage(form.get('nextpage')))
       
        # Check for user in other auth modules
        for auth_mod in auth_modules:
            if auth_mod.authenticate(form['username'], form['password']):
                session['logged_in'] = True
                session['username'] = form['username']
                session['user_groups'] = getUserRoles(form['username'])
                return redirect(_sanitize_nextpage(form.get('nextpage')))

        # Authenticate against the dsip_user table (multi-user support)
        # Passwords are AES-CTR encrypted (same scheme as /api/v1/auth/login)
        db = startSession()
        try:
            db_user = db.query(dSIPUser).filter(dSIPUser.username == form['username']).first()
            if db_user is not None and db_user.password:
                try:
                    decrypted = AES_CTR.decrypt(db_user.password)
                except Exception:
                    decrypted = None
                if decrypted and secrets.compare_digest(decrypted, form['password']):
                    session['logged_in'] = True
                    session['username'] = form['username']
                    session['user_groups'] = getUserRoles(form['username'])
                    return redirect(_sanitize_nextpage(form.get('nextpage')))
        finally:
            db.close()

        # if we got here auth failed
        flash('Wrong Username or Password')
        return redirect(url_for('index'))

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/logout')
def logout():
    try:
        if (settings.DEBUG):
            debugEndpoint()

        session.pop('logged_in', None)
        session.pop('username', None)
        session.pop('user_groups', None)
        return redirect(url_for('index'))

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/users')
@require_permissions(['dsip_admin'])
def users():
    """
    Display the multi-user management page (admin only).

    Users come from the existing dsip_user table; the GUI creates/updates/
    deletes users through the existing /api/v1/auth/user API.
    """
    try:
        if settings.DEBUG:
            debugEndpoint()

        db = startSession()
        try:
            rows = db.query(dSIPUser).all()
            users_data = [{
                'id': user.id,
                'username': user.username,
                'firstname': user.firstname or '',
                'lastname': user.lastname or '',
                'roles': getUserRoles(user.username),
            } for user in rows]
        finally:
            db.close()

        return render_template('users.html', users=users_data, version=settings.VERSION)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex, log_ex=False, print_ex=True, showstack=False)
        error = "server"
        return showError(type=error)


app.add_url_rule('/carriergroups', view_func=displayCarrierGroups, methods=['GET'])
app.add_url_rule('/carriergroups/<int:gwgroup>', view_func=displayCarrierGroups, methods=['GET'])


@app.route('/carriergroups', methods=['POST'])
def addUpdateCarrierGroups():
    """
    Add or Update a group of carriers
    """

    # TODO: toss this in a decorator func with error handling and use for gui auth checks
    if not session.get('logged_in'):
        return redirect(url_for('index'))

    return addCarrierGroups()


@app.route('/carriergroupdelete', methods=['POST'])
def deleteCarrierGroups():
    """
    Delete a group of carriers
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        gwgroup = form['gwgroup']
        gwlist = form['gwlist'] if 'gwlist' in form else ''

        Gwgroup = db.query(GatewayGroups).filter(GatewayGroups.id == gwgroup)
        gwgroup_row = Gwgroup.first()
        if gwgroup_row is None:
            return displayCarrierGroups()

        db.query(Address).filter(
            Address.tag.regexp_match(f'gwgroup:{gwgroup}(,|$)')
        ).delete(synchronize_session=False)
        db.query(UAC).filter(
            UAC.l_uuid == gwgroup_row.id
        ).delete(synchronize_session=False)
        db.query(Dispatcher).filter(
            Dispatcher.setid == gwgroup
        ).delete(synchronize_session=False)
        # validate this group has gateways assigned to it
        if len(gwlist) > 0:
            GWs = db.query(Gateways).filter(Gateways.gwid.in_(list(map(int, gwlist.split(",")))))
            GWs.delete(synchronize_session=False)
        Gwgroup.delete(synchronize_session=False)

        db.commit()
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayCarrierGroups()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


app.add_url_rule('/carriers', view_func=displayCarriers, methods=['GET'])
app.add_url_rule('/carriers/<int:gwid>', view_func=displayCarriers, methods=['GET'])
app.add_url_rule('/carriers/group/<int:gwgroup>', view_func=displayCarriers, methods=['GET'])
app.add_url_rule('/carriers', view_func=addUpdateCarriers, methods=['POST'])


@app.route('/carrierdelete', methods=['POST'])
def deleteCarriers():
    """
    Delete a carrier
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        gwid = form['gwid']
        hostname = form['ip_addr'] if len(form['ip_addr']) > 0 else ''
        gwgroup = form['gwgroup'] if 'gwgroup' in form else ''
        related_rules = json.loads(form['related_rules']) if 'related_rules' in form else ''

        sip_addr = safeUriToHost(hostname, default_port=5060)

        Gateway = db.query(Gateways).filter(Gateways.gwid == gwid)
        Gateway_Row = Gateway.first()
        gw_fields = strFieldsToDict(Gateway_Row.description)

        # find associated gwgroup if not provided
        if len(gwgroup) <= 0:
            gwgroup = gw_fields['gwgroup'] if 'gwgroup' in gw_fields else ''

        # remove associated address if exists
        if 'addr_id' in gw_fields:
            Addr = db.query(Address).filter(Address.id == gw_fields['addr_id'])
            Addr.delete(synchronize_session=False)

        # grab any related carrier groups
        Gatewaygroups = db.execute(
            text('SELECT * FROM dr_gw_lists WHERE FIND_IN_SET(:gwid, dr_gw_lists.gwlist)'),
            {'gwid': gwid}
        )

        # remove gateway
        Gateway.delete(synchronize_session=False)

        # remove from carrier from dispatcher
        db.query(Dispatcher).filter(
            Dispatcher.description.regexp_match(f'gwid={gwid}(;|$)')
        ).delete(synchronize_session=False)

        # remove carrier from gwlist in carrier group
        for Gatewaygroup in Gatewaygroups:
            gwlist = list(filter(None, Gatewaygroup[1].split(",")))
            gwlist.remove(gwid)
            db.query(GatewayGroups).filter(GatewayGroups.id == str(Gatewaygroup[0])).update(
                {'gwlist': ','.join(gwlist)}, synchronize_session=False)

        # remove carrier from gwlist in carrier rules
        if len(related_rules) > 0:
            rule_ids = related_rules.keys()
            rules = db.query(OutboundRoutes).filter(OutboundRoutes.ruleid.in_(rule_ids)).all()
            for rule in rules:
                gwlist = list(filter(None, rule.gwlist.split(",")))
                gwlist.remove(gwid)
                rule.gwlist = ','.join(gwlist)

        db.commit()
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayCarriers(gwgroup=gwgroup)

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/endpointgroups')
def displayEndpointGroups():
    """
    Display Endpoint Groups / Endpoints in the view
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        # NOTE: not including IPv6 address here as we only need to connect over IPv4 to fusion DB
        return render_template('endpointgroups.html', dsiprouter_ip=settings.EXTERNAL_IP_ADDR,
            DEFAULT_auth_domain=settings.DEFAULT_AUTH_DOMAIN)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/numberenrichment')
def displayNumberEnrichment():
    """
    Display Endpoint Groups / Endpoints in the view
    """

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        return render_template('dnid_enrichment.html')

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/cdrs')
def displayCDRS():
    """
    Display Endpoint Groups / Endpoints in the view
    """
    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_CORE')
        if license_status == 0:
            return render_template('license_required.html', msg='DSIP_CORE license is required to use this feature')

        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')

        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')


        return render_template('cdrs.html')

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/licensing')
def displayLicenseManager():
    """
    Display License Manager page
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        return render_template('license_manager.html')

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


# TODO: why are we doing this weird api workaround, instead of making the gui and api separate??
@app.route('/endpointgroups', methods=['POST'])
def addUpdateEndpointGroups():
    """
    Add or Update a PBX / Endpoint
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        # form = stripDictVals(request.form.to_dict())
        #
        # TODO: change ip_addr field to hostname or domainname, we already support this
        # gwid = form['gwid']
        # gwgroupid = request.form.get("gwgroup", None)
        name = request.form.get("name", None)
        # ip_addr = request.form.get("ip_addr", None)
        # strip = form['strip'] if len(form['strip']) > 0 else "0"
        # prefix = form['prefix'] if len(form['prefix']) > 0 else ""
        # authtype = form['authtype']
        # fusionpbx_db_server = form['fusionpbx_db_server']
        # fusionpbx_db_username = form['fusionpbx_db_username']
        # fusionpbx_db_password = form['fusionpbx_db_password']
        # auth_username = form['auth_username']
        # auth_password = form['auth_password']
        # auth_domain = form['auth_domain'] if len(form['auth_domain']) > 0 else settings.DEFAULT_AUTH_DOMAIN
        # calllimit = form['calllimit'] if len(form['calllimit']) > 0 else ""
        #
        # multi_tenant_domain_enabled = False
        # multi_tenant_domain_type = dSIPMultiDomainMapping.FLAGS.TYPE_UNKNOWN.value
        # single_tenant_domain_enabled = False
        # single_tenant_domain_type = dSIPDomainMapping.FLAGS.TYPE_UNKNOWN.value

        if name is not None:
            Gwgroup = GatewayGroups(name, type=settings.FLT_PBX)
            db.add(Gwgroup)
            db.commit()

        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayEndpointGroups()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


# TODO: is this route still in use?
@app.route('/pbxdelete', methods=['POST'])
def deletePBX():
    """
    Delete a PBX / Endpoint
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        gwid = form['gwid']
        name = form['name']

        gateway = db.query(Gateways).filter(Gateways.gwid == gwid)
        gateway.delete(synchronize_session=False)
        address = db.query(Address).filter(
            Address.tag.regexp_match(f'name:{name}(,|$)')
        )
        address.delete(synchronize_session=False)
        subscriber = db.query(Subscribers).filter(Subscribers.rpid == gwid)
        subscriber.delete(synchronize_session=False)
        address.delete(synchronize_session=False)

        domainmultimapping = db.query(dSIPMultiDomainMapping).filter(dSIPMultiDomainMapping.pbx_id == gwid)
        res = domainmultimapping.options(load_only("domain_list", "attr_list")).first()
        if res is not None:
            # make sure mapping has domains
            if len(res.domain_list) > 0:
                domains = list(map(int, filter(None, res.domain_list.split(","))))
                domain = db.query(Domain).filter(Domain.id.in_(domains))
                domain.delete(synchronize_session=False)
            # make sure mapping has attributes
            if len(res.attr_list) > 0:
                attrs = list(map(int, filter(None, res.attr_list.split(","))))
                domainattrs = db.query(DomainAttrs).filter(DomainAttrs.id.in_(attrs))
                domainattrs.delete(synchronize_session=False)

            # delete the entry in the multi domain mapping table
            domainmultimapping.delete(synchronize_session=False)

        db.commit()
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayEndpointGroups()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/inboundmapping')
def displayInboundMapping():
    """
    Displaying of dr_rules table (inbound routes only)\n
    Partially Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        res = db.execute(
            text("""
SELECT * FROM (
    SELECT r.ruleid, r.groupid, r.prefix, r.gwlist, r.description AS rule_description, g.id AS gwgroupid, g.description AS gwgroup_description FROM dr_rules AS r LEFT JOIN dr_gw_lists AS g ON g.id = REPLACE(r.gwlist, '#', '') WHERE r.groupid = :flt_inbound
) AS t1 LEFT JOIN (
    SELECT hf.dr_ruleid AS hf_ruleid, hf.dr_groupid AS hf_groupid, hf.did AS hf_fwddid, g.id AS hf_gwgroupid FROM dsip_hardfwd AS hf LEFT JOIN dr_rules AS r ON hf.dr_groupid = r.groupid LEFT JOIN dr_gw_lists AS g ON g.id = REPLACE(r.gwlist, '#', '') WHERE hf.dr_groupid <> :flt_outbound
    UNION ALL
    SELECT hf.dr_ruleid AS hf_ruleid, hf.dr_groupid AS hf_groupid, hf.did AS hf_fwddid, NULL AS hf_gwgroupid FROM dsip_hardfwd AS hf LEFT JOIN dr_rules AS r ON hf.dr_ruleid = r.ruleid WHERE hf.dr_groupid = :flt_outbound
) AS t2 ON t1.ruleid = t2.hf_ruleid LEFT JOIN (
    SELECT ff.dr_ruleid AS ff_ruleid, ff.dr_groupid AS ff_groupid, ff.did AS ff_fwddid, g.id AS ff_gwgroupid FROM dsip_failfwd AS ff LEFT JOIN dr_rules AS r ON ff.dr_groupid = r.groupid LEFT JOIN dr_gw_lists AS g ON g.id = REPLACE(r.gwlist, '#', '') WHERE ff.dr_groupid <> :flt_outbound
    UNION ALL
    SELECT ff.dr_ruleid AS ff_ruleid, ff.dr_groupid AS ff_groupid, ff.did AS ff_fwddid, NULL AS ff_gwgroupid FROM dsip_failfwd AS ff LEFT JOIN dr_rules AS r ON ff.dr_ruleid = r.ruleid WHERE ff.dr_groupid = :flt_outbound
) AS t3 ON t1.ruleid = t3.ff_ruleid"""), {"flt_inbound": settings.FLT_INBOUND, "flt_outbound": settings.FLT_OUTBOUND})

        epgroups = db.query(GatewayGroups).filter(
            GatewayGroups.description.regexp_match(GatewayGroups.FILTER.ENDPOINT.value)
        ).all()
        gwgroups = db.query(GatewayGroups).filter(
            GatewayGroups.description.regexp_match(GatewayGroups.FILTER.ENDPOINT_OR_CARRIER.value)
        ).all()

        gatewayList = db.query(Gateways).all()

        # sort endpoint groups by name
        epgroups.sort(key=lambda x: strFieldsToDict(x.description)['name'].lower())
        # sort gateway groups by type then by name
        gwgroups.sort(key=lambda x: (strFieldsToDict(x.description)['type'], strFieldsToDict(x.description)['name'].lower()))

        dids = []
        if len(settings.FLOWROUTE_ACCESS_KEY) > 0 and len(settings.FLOWROUTE_SECRET_KEY) > 0:
            try:
                dids = numbers_api.getNumbers()
                # print("The did's returned: {}".format(dids))
            except http_exceptions.HTTPException as ex:
                debugException(ex)
                return showError(type="http", code=ex.code, msg="Flowroute Credentials Not Valid")

        return render_template('inboundmapping.html', rows=res, gwgroups=gwgroups, epgroups=epgroups, imported_dids=dids, gatewayList=gatewayList)

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/inboundmapping', methods=['POST'])
def addUpdateInboundMapping():
    """
    Adding and Updating of dr_rules table (inbound routes only)\n
    Partially Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        # get form data
        ruleid = form['ruleid'] if 'ruleid' in form else None
        gwgroupid = form['gwgroupid'] if 'gwgroupid' in form and form['gwgroupid'] != "0" else ''
        prefix = form['prefix'] if 'prefix' in form else ''
        desc_dict = {'name': form['rulename']} if 'rulename' in form else {}
        hardfwd_enabled = int(form['hardfwd_enabled'])
        hf_gwgroupid = form['hf_gwgroupid'] if 'hf_gwgroupid' in form and form['hf_gwgroupid'] != "0" else ''
        hf_groupid = form['hf_groupid'] if 'hf_groupid' in form else ''
        hf_fwddid = form['hf_fwddid'] if 'hf_fwddid' in form else ''
        failfwd_enabled = int(form['failfwd_enabled'])
        ff_gwgroupid = form['ff_gwgroupid'] if 'ff_gwgroupid' in form and form['ff_gwgroupid'] != "0" else ''
        ff_groupid = form['ff_groupid'] if 'ff_groupid' in form else ''
        ff_fwddid = form['ff_fwddid'] if 'ff_fwddid' in form else ''

        fwdgroupid = None

        # TODO: seperate redundant code into functions
        # TODO  need to add support for updating and deleting a LB Rule

        # Adding
        if not ruleid:
            inserts = []

            # don't allow duplicate entries
            if db.query(InboundMapping).filter(InboundMapping.prefix == prefix).filter(InboundMapping.groupid == settings.FLT_INBOUND).scalar():
                raise http_exceptions.BadRequest("Duplicate DID's are not allowed")

            if "lb_" in gwgroupid:
                x = gwgroupid.split("_")
                gwgroupid = x[1]
                desc_dict['lb_enabled'] = '1'
            else:
                desc_dict['lb_enabled'] = '0'
            description = dictToStrFields(desc_dict)
            # we only support a single gwgroup at this time
            gwlist = '#{}'.format(gwgroupid) if len(gwgroupid) > 0 else ''
            #     dispatcher_id = x[2].zfill(4)
            #
            #     Gateway = db.query(Gateways).filter(Gateways.description.like("%drouting_to_dispatcher%"), Gateways.address == "localhost", Gateways.strip == 0, Gateways.pri_prefix == dispatcher_id, Gateways.type == settings.FLT_PBX).first()
            #
            #     if not Gateway:
            #         # Create a gateway
            #         Gateway = Gateways("drouting_to_dispatcher", "localhost", 0, dispatcher_id, settings.FLT_PBX, gwgroup=gwgroupid)
            #
            #         db.add(Gateway)
            #         db.flush()
            #
            #     addresses = [Address("myself", settings.INTERNAL_IP_ADDR, 32, 1, gwgroup=gwgroupid)]
            #     if settings.IPV6_ENABLED:
            #         addresses.append(Address("myself", settings.INTERNAL_IP6_ADDR, 32, 1, gwgroup=gwgroupid))
            #     db.add_all(addresses)
            #
            #     # Define an Inbound Mapping that maps to the newly created gateway
            #     gwlist = Gateway.gwid
            #     IMap = InboundMapping(settings.FLT_INBOUND, prefix, gwlist, description)
            #     db.add(IMap)
            #
            #     db.commit()
            #     return displayInboundMapping()

            IMap = InboundMapping(settings.FLT_INBOUND, prefix, gwlist, description)
            inserts.append(IMap)
            _sync_number_status_from_inbound_route(db, prefix, gwlist)

            # find last rule in dr_rules
            res = db.execute(
                text("SELECT AUTO_INCREMENT FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=:db_name AND TABLE_NAME='dr_rules'"),
                {"db_name": settings.KAM_DB_NAME}
            ).first()
            ruleid = int(res[0])

            if hardfwd_enabled:
                # when gwgroup is set we need to create a dr_rule that maps to the gwlist of that gwgroup
                if len(hf_gwgroupid) > 0:
                    gwlist = '#{}'.format(hf_gwgroupid)

                    # find last forwarding rule
                    lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                        InboundMapping.groupid.desc()).first()

                    # Start forwarding routes with a groupid set in settings (default is 20000)
                    if lastfwd is None:
                        fwdgroupid = settings.FLT_FWD_MIN
                    else:
                        fwdgroupid = int(lastfwd.groupid) + 1

                    hfwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Hard Forward from {} to DID {}'.format(prefix, hf_fwddid))
                    inserts.append(hfwd)
                # if no gwgroup selected we dont need dr_rules we set dr_groupid to FLT_OUTBOUND and we create hardfwd/failfwd rules
                else:
                    fwdgroupid = settings.FLT_OUTBOUND

                hfwd_htable = dSIPHardFwd(ruleid, hf_fwddid, fwdgroupid)
                inserts.append(hfwd_htable)

            if failfwd_enabled:
                # when gwgroup is set we need to create a dr_rule that maps to the gwlist of that gwgroup
                if len(ff_gwgroupid) > 0:
                    gwlist = '#{}'.format(ff_gwgroupid)

                    # skip lookup if we just found the groupid
                    if fwdgroupid is not None:
                        fwdgroupid += 1
                    else:
                        # find last forwarding rule
                        lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                            InboundMapping.groupid.desc()).first()

                        # Start forwarding routes with a groupid set in settings (default is 20000)
                        if lastfwd is None:
                            fwdgroupid = settings.FLT_FWD_MIN
                        else:
                            fwdgroupid = int(lastfwd.groupid) + 1

                    ffwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Failover Forward from {} to DID {}'.format(prefix, ff_fwddid))
                    inserts.append(ffwd)
                # if no gwgroup selected we dont need dr_rules we set dr_groupid to FLT_OUTBOUND and we create hardfwd/failfwd rules
                else:
                    fwdgroupid = settings.FLT_OUTBOUND

                ffwd_htable = dSIPFailFwd(ruleid, ff_fwddid, fwdgroupid)
                inserts.append(ffwd_htable)

            db.add_all(inserts)

            # enabling/disabling load balancing on one route must enable them all due to current limitations
            db.flush()
            if desc_dict['lb_enabled'] == '1':
                lb_find = 'lb_enabled:0'
                lb_repl = 'lb_enabled:1'
            else:
                lb_find = 'lb_enabled:1'
                lb_repl = 'lb_enabled:0'
            for row in db.query(InboundMapping).filter(
                InboundMapping.groupid == settings.FLT_INBOUND
            ).filter(
                InboundMapping.gwlist == IMap.gwlist
            ).filter(
                InboundMapping.ruleid != IMap.ruleid
            ):
                row.description = row.description.replace(lb_find, lb_repl)

        # Updating
        else:
            inserts = []

            if "lb_" in gwgroupid:
                # logging.info("In the load balancing update logic")
                x = gwgroupid.split("_")
                gwgroupid = x[1]
                desc_dict['lb_enabled'] = '1'
            else:
                desc_dict['lb_enabled'] = '0'
            description = dictToStrFields(desc_dict)
            # we only support a single gwgroup at this time
            gwlist = '#{}'.format(gwgroupid) if len(gwgroupid) > 0 else ''
            # dispatcher_id = x[2].zfill(4)
            #
            # # logging.info("Searching for the gateway by description")
            # # Create a gateway
            # Gateway = db.query(Gateways).filter(Gateways.description.like(gwgroupid) & Gateways.description.like("lb:{}".format(dispatcher_id))).first()
            # if Gateway:
            #     logging.info("Gateway found")
            #     fields = strFieldsToDict(Gateway.description)
            #     fields['lb'] = dispatcher_id
            #     fields['gwgroup'] = gwgroupid
            #     Gateway.update({'prefix': dispatcher_id, 'description': dictToStrFields(fields)})
            # else:
            #     # logging.info("Gateway not found")
            #     Gateway = db.query(Gateways).filter(Gateways.description.like("%drouting_to_dispatcher%"), Gateways.address == "localhost", Gateways.strip == 0, Gateways.pri_prefix == dispatcher_id, Gateways.type == settings.FLT_PBX).first()
            #     if not Gateway:
            #         logging.info("Gateway not found, creating new gateway")
            #         # Create a gateway
            #         Gateway = Gateways("drouting_to_dispatcher", "localhost", 0, dispatcher_id, settings.FLT_PBX, gwgroup=gwgroupid)
            #         db.add(Gateway)
            #         db.flush()
            #
            #     # Gateway = Gateways("drouting_to_dispatcher", "localhost", 0, dispatcher_id, settings.FLT_PBX, gwgroup=gwgroupid)
            #     # db.add(Gateway)
            #
            # db.flush()
            # # Assign Gateway id to the gateway list
            # gwlist = Gateway.gwid
            #
            # try:
            #     if not db.query(Address).filter(Address.ip_addr == settings.INTERNAL_IP_ADDR).scalar():
            #         db.add(Address("myself", settings.INTERNAL_IP_ADDR, 32, 1, gwgroup=gwgroupid))
            #     if settings.IPV6_ENABLED:
            #         if not db.query(Address).filter(Address.ip_addr == settings.INTERNAL_IP6_ADDR).scalar():
            #             db.add(Address("myself", settings.INTERNAL_IP6_ADDR, 32, 1, gwgroup=gwgroupid))
            # except sql_exceptions.MultipleResultsFound as ex:
            #     logging.info("Multiple Address rows found")

            IMap = db.query(InboundMapping).filter(InboundMapping.ruleid == ruleid).first()
            IMap.prefix = prefix
            IMap.gwlist = gwlist
            IMap.description = description
            _sync_number_status_from_inbound_route(db, IMap.prefix, IMap.gwlist)

            hardfwd_exists = True if db.query(dSIPHardFwd).filter(dSIPHardFwd.dr_ruleid == ruleid).scalar() else False
            db.flush()

            if hardfwd_enabled:

                # create fwd htable if it does not exist
                if not hardfwd_exists:
                    # only create rule if gwgroup has been selected
                    if len(hf_gwgroupid) > 0:
                        gwlist = '#{}'.format(hf_gwgroupid)

                        # find last forwarding rule
                        lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                            InboundMapping.groupid.desc()).first()

                        # Start forwarding routes with a groupid set in settings (default is 20000)
                        if lastfwd is None:
                            fwdgroupid = settings.FLT_FWD_MIN
                        else:
                            fwdgroupid = int(lastfwd.groupid) + 1

                        hfwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Hard Forward from {} to DID {}'.format(prefix, hf_fwddid))
                        inserts.append(hfwd)
                    # if no gwgroup selected we dont need dr_rules we set dr_groupid to FLT_OUTBOUND and we create htable
                    else:
                        fwdgroupid = settings.FLT_OUTBOUND

                    hfwd_htable = dSIPHardFwd(ruleid, hf_fwddid, fwdgroupid)
                    inserts.append(hfwd_htable)

                # update existing fwd htable
                else:
                    # intially set fwdgroupid to update (if we create new rule it will change)
                    fwdgroupid = int(hf_groupid) if len(hf_gwgroupid) > 0 else settings.FLT_OUTBOUND

                    # only update rule if one exists, which we know only happens if groupid != FLT_OUTBOUND
                    if hf_groupid != str(settings.FLT_OUTBOUND):
                        # if gwgroup is selected we update the rule, if not selected we delete the rule
                        if len(hf_gwgroupid) > 0:
                            gwlist = '#{}'.format(hf_gwgroupid)
                            db.query(InboundMapping).filter(InboundMapping.groupid == hf_groupid).update(
                                {'prefix': '', 'gwlist': gwlist, 'description': 'name:Hard Forward from {} to DID {}'.format(prefix, hf_fwddid)},
                                synchronize_session=False)
                        else:
                            hf_rule = db.query(InboundMapping).filter(
                                ((InboundMapping.groupid == hf_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                                ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
                            if hf_rule.scalar():
                                hf_rule.delete(synchronize_session=False)
                    else:
                        # if gwgroup is selected we create the rule
                        if len(hf_gwgroupid) > 0:
                            gwlist = '#{}'.format(hf_gwgroupid)

                            # find last forwarding rule
                            lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                                InboundMapping.groupid.desc()).first()

                            # Start forwarding routes with a groupid set in settings (default is 20000)
                            if lastfwd is None:
                                fwdgroupid = settings.FLT_FWD_MIN
                            else:
                                fwdgroupid = int(lastfwd.groupid) + 1

                            hfwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Hard Forward from {} to DID {}'.format(prefix, hf_fwddid))
                            inserts.append(hfwd)

                    db.query(dSIPHardFwd).filter(dSIPHardFwd.dr_ruleid == ruleid).update(
                        {'did': hf_fwddid, 'dr_groupid': fwdgroupid}, synchronize_session=False)

            else:
                # delete existing fwd htable and possibly fwd rule
                if hardfwd_exists:
                    hf_rule = db.query(InboundMapping).filter(
                        ((InboundMapping.groupid == hf_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                        ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
                    if hf_rule.scalar():
                        hf_rule.delete(synchronize_session=False)
                    hf_htable = db.query(dSIPHardFwd).filter(dSIPHardFwd.dr_ruleid == ruleid)
                    hf_htable.delete(synchronize_session=False)

            failfwd_exists = True if db.query(dSIPFailFwd).filter(dSIPFailFwd.dr_ruleid == ruleid).scalar() else False
            db.flush()

            if failfwd_enabled:

                # create fwd htable if it does not exist
                if not failfwd_exists:
                    # only create rule if gwgroup has been selected
                    if len(ff_gwgroupid) > 0:
                        gwlist = '#{}'.format(ff_gwgroupid)

                        # find last forwarding rule
                        lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                            InboundMapping.groupid.desc()).first()

                        # Start forwarding routes with a groupid set in settings (default is 20000)
                        if lastfwd is None:
                            fwdgroupid = settings.FLT_FWD_MIN
                        else:
                            fwdgroupid = int(lastfwd.groupid) + 1

                        ffwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Failover Forward from {} to DID {}'.format(prefix, ff_fwddid))
                        inserts.append(ffwd)
                    # if no gwgroup selected we dont need dr_rules we set dr_groupid to FLT_OUTBOUND and we create htable
                    else:
                        fwdgroupid = settings.FLT_OUTBOUND

                    ffwd_htable = dSIPFailFwd(ruleid, ff_fwddid, fwdgroupid)
                    inserts.append(ffwd_htable)

                # update existing fwd htable
                else:
                    # intially set fwdgroupid to update (if we create new rule it will change)
                    fwdgroupid = int(ff_groupid) if len(ff_gwgroupid) > 0 else settings.FLT_OUTBOUND

                    # only update rule if one exists, which we know only happens if groupid != FLT_OUTBOUND
                    if ff_groupid != str(settings.FLT_OUTBOUND):
                        # if gwgroup is selected we update the rule, if not selected we delete the rule
                        if len(ff_gwgroupid) > 0:
                            gwlist = '#{}'.format(ff_gwgroupid)
                            db.query(InboundMapping).filter(InboundMapping.groupid == ff_groupid).update(
                                {'prefix': '', 'gwlist': gwlist, 'description': 'name:Failover Forward from {} to DID {}'.format(prefix, ff_fwddid)},
                                synchronize_session=False)
                        else:
                            ff_rule = db.query(InboundMapping).filter(
                                ((InboundMapping.groupid == ff_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                                ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
                            if ff_rule.scalar():
                                ff_rule.delete(synchronize_session=False)
                    else:
                        # if gwgroup is selected we create the rule
                        if len(ff_gwgroupid) > 0:
                            gwlist = '#{}'.format(ff_gwgroupid)

                            # find last forwarding rule
                            lastfwd = db.query(InboundMapping).filter(InboundMapping.groupid >= settings.FLT_FWD_MIN).order_by(
                                InboundMapping.groupid.desc()).first()

                            # Start forwarding routes with a groupid set in settings (default is 20000)
                            if lastfwd is None:
                                fwdgroupid = settings.FLT_FWD_MIN
                            else:
                                fwdgroupid = int(lastfwd.groupid) + 1

                            ffwd = InboundMapping(fwdgroupid, '', gwlist, 'name:Failover Forward from {} to DID {}'.format(prefix, ff_fwddid))
                            inserts.append(ffwd)

                    db.query(dSIPFailFwd).filter(dSIPFailFwd.dr_ruleid == ruleid).update(
                        {'did': ff_fwddid, 'dr_groupid': fwdgroupid}, synchronize_session=False)

            else:
                # delete existing fwd htable and possibly fwd rule
                if failfwd_exists:
                    ff_rule = db.query(InboundMapping).filter(
                        ((InboundMapping.groupid == ff_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                        ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
                    if ff_rule.scalar():
                        ff_rule.delete(synchronize_session=False)
                    ff_htable = db.query(dSIPFailFwd).filter(dSIPFailFwd.dr_ruleid == ruleid)
                    ff_htable.delete(synchronize_session=False)

            if len(inserts) > 0:
                db.add_all(inserts)

            # enabling/disabling load balancing on one route must enable them all due to current limitations
            db.flush()
            if desc_dict['lb_enabled'] == '1':
                lb_find = 'lb_enabled:0'
                lb_repl = 'lb_enabled:1'
            else:
                lb_find = 'lb_enabled:1'
                lb_repl = 'lb_enabled:0'
            for row in db.query(InboundMapping).filter(
                InboundMapping.groupid == settings.FLT_INBOUND
            ).filter(
                InboundMapping.gwlist == IMap.gwlist
            ).filter(
                InboundMapping.ruleid != IMap.ruleid
            ):
                row.description = row.description.replace(lb_find, lb_repl)

        db.commit()
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayInboundMapping()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/inboundmappingdelete', methods=['POST'])
def deleteInboundMapping():
    """
    Deleting of dr_rules table (inbound routes only)\n
    Partially Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        ruleid = form['ruleid']
        hf_ruleid = form['hf_ruleid']
        hf_groupid = form['hf_groupid']
        ff_ruleid = form['ff_ruleid']
        ff_groupid = form['ff_groupid']

        im_rule = db.query(InboundMapping).filter(InboundMapping.ruleid == ruleid).first()
        # Delete the gateway if it's being used for Load Balancing
        if '#' not in im_rule.gwlist:
            dispatcher_gateway = db.query(Gateways).filter(Gateways.gwid == im_rule.gwlist)
            dispatcher_gateway.delete(synchronize_session=False)
        # Delete the rule now
        db.delete(im_rule)
        _sync_number_status_from_inbound_route(db, im_rule.prefix, '')

        if len(hf_ruleid) > 0:
            # no dr_rules created for fwding without a gwgroup selected
            hf_rule = db.query(InboundMapping).filter(
                ((InboundMapping.groupid == hf_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
            if hf_rule.scalar():
                hf_rule.delete(synchronize_session=False)
            hf_htable = db.query(dSIPHardFwd).filter(dSIPHardFwd.dr_ruleid == ruleid)
            hf_htable.delete(synchronize_session=False)

        if len(ff_ruleid) > 0:
            # no dr_rules created for fwding without a gwgroup selected
            ff_rule = db.query(InboundMapping).filter(
                ((InboundMapping.groupid == ff_groupid) & (InboundMapping.groupid != settings.FLT_OUTBOUND)) |
                ((InboundMapping.ruleid == ruleid) & (InboundMapping.groupid == settings.FLT_OUTBOUND)))
            if ff_rule.scalar():
                ff_rule.delete(synchronize_session=False)
            ff_htable = db.query(dSIPFailFwd).filter(dSIPFailFwd.dr_ruleid == ruleid)
            ff_htable.delete(synchronize_session=False)

        db.commit()

        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayInboundMapping()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()

# TODO: add support for hard/fail forwarding
def processInboundMappingImport(filename, override_gwgroupid, db):
    try:
        # sql = insert(
        #     InboundMapping
        # ).values(
        #     groupid=str(settings.FLT_INBOUND),
        #     prefix=bindparam("prefix"),
        #     gwlist=bindparam("gwlist"),
        #     description=f'name:{bindparam("name")}',
        # ).on_duplicate_key_update(
        #     prefix=bindparam("prefix"),
        #     gwlist=bindparam("gwlist"),
        #     # description=bindparam('name', callable_=lambda name: text(f"REGEXP_REPLACE(description, '(.*?)name:[^,|$]*(.*?)', '\\1name:{name}\\2')"),
        # )
        insert_sql = text("""
INSERT INTO dr_rules (groupid, prefix, timerec, routeid, gwlist, description)
VALUES (:groupid, :prefix, '', '', :gwlist, CONCAT('name:', :name))
        """)
        update_sql = text("""
UPDATE dr_rules SET
prefix = :prefix, gwlist = :gwlist, description = REGEXP_REPLACE(description, '(.*?)name:[^,|$]*(.*?)', CONCAT('\\\\1name:', :name, '\\\\2'))
WHERE prefix = :prefix
        """)
        insert_sql_args = []
        update_sql_args = []
        # prefix: sql_args
        dids_uploaded = {}

        with open(os.path.join(settings.UPLOAD_FOLDER, filename), 'r', newline='') as csv_file:
            csv_file = csv.DictReader(csv_file)

            for row in csv_file:
                if len(row) == 0:
                    continue

                prefix = row['DID']
                if override_gwgroupid is not None:
                    gwlist = override_gwgroupid
                else:
                    gwlist = f'#{row["EndpointGroupID"]}'
                name = row["Name"]

                dids_uploaded[prefix] = {'groupid': str(settings.FLT_INBOUND), 'prefix': prefix, 'gwlist': gwlist, 'name': name}

        # bulk SELECT
        select_sql = select(InboundMapping.prefix).filter(
            (InboundMapping.groupid == settings.FLT_INBOUND) &
            (InboundMapping.prefix.in_(dids_uploaded.keys()))
        )
        existing_dids = db.execute(select_sql).scalars().all()
        for did in dids_uploaded:
            if did in existing_dids:
                update_sql_args.append(dids_uploaded[did])
            else:
                insert_sql_args.append(dids_uploaded[did])

        db.execute(insert_sql, insert_sql_args)
        db.execute(update_sql, update_sql_args)
        db.commit()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)


@app.route('/inboundmappingimport', methods=['POST'])
def importInboundMapping():
    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        # get form data
        gwgroupid = form['gwgroupid'] if 'gwgroupid' in form else None

        if 'file' not in request.files:
            flash('No file part')
            return redirect(url_for('displayInboundMapping'))
        file = request.files['file']
        # if user does not select file, browser also
        # submit a empty part without filename
        if file.filename == '':
            flash('No selected file')
            return redirect(request.url)
        if file and allowed_file(file.filename, ALLOWED_EXTENSIONS={'csv'}):
            filename = secure_filename(file.filename)
            file.save(os.path.join(settings.UPLOAD_FOLDER, filename))
            processInboundMappingImport(filename, gwgroupid, db)
            flash('DIDs were successfully imported')
            getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
            return redirect(url_for('displayInboundMapping', filename=filename))

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/teleblock')
def displayTeleBlock():
    """
    Display teleblock settings in view
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        teleblock = {}
        teleblock["gw_enabled"] = settings.TELEBLOCK_GW_ENABLED
        teleblock["gw_ip"] = settings.TELEBLOCK_GW_IP
        teleblock["gw_port"] = settings.TELEBLOCK_GW_PORT
        teleblock["media_ip"] = settings.TELEBLOCK_MEDIA_IP
        teleblock["media_port"] = settings.TELEBLOCK_MEDIA_PORT

        return render_template('teleblock.html', teleblock=teleblock)

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/teleblock', methods=['POST'])
def addUpdateTeleBlock():
    """
    Update teleblock config file settings
    """

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        form = stripDictVals(request.form.to_dict())

        # Update the teleblock settings
        teleblock = {}
        teleblock['TELEBLOCK_GW_ENABLED'] = int(form.get('gw_enabled', 0))
        teleblock['TELEBLOCK_GW_IP'] = form['gw_ip']
        teleblock['TELEBLOCK_GW_PORT'] = form['gw_port']
        teleblock['TELEBLOCK_MEDIA_IP'] = form['media_ip']
        teleblock['TELEBLOCK_MEDIA_PORT'] = form['media_port']

        updateConfig(settings, teleblock, hot_reload=True)

        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayTeleBlock()

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/transnexus')
def displayTransNexus(msg=None):
    """
    Display TransNexus settings in view
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_TRANSNEXUS')
        if license_status == 0:
            return render_template('license_required.html', msg=None)

        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')

        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')

        return render_template(
            'transnexus.html',
            msg=msg
        )

    except WoocommerceError as ex:
        return render_template('license_required.html', msg=str(ex))
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/transnexus', methods=['POST'])
def addUpdateTransNexus():
    """
    Update TransNexus config file settings
    """

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_TRANSNEXUS')
        if license_status == 0:
            return render_template('license_required.html', msg=None)

        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')

        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')

        form = stripDictVals(request.form.to_dict())

        # Update the TransNexus settings
        tn_settings = {}
        if 'authservice_enabled' in form:
            tn_settings['TRANSNEXUS_AUTHSERVICE_ENABLED'] = int(form['authservice_enabled'])
            tn_settings["TRANSNEXUS_AUTHSERVICE_HOST"] = form['authservice_host']
        else:
            # It was disabled so the form field was not sent over
            tn_settings['TRANSNEXUS_AUTHSERVICE_ENABLED'] = 0
        if 'verifyservice_enabled' in form:
            tn_settings['TRANSNEXUS_VERIFYSERVICE_ENABLED'] = int(form['verifyservice_enabled'])
            tn_settings["TRANSNEXUS_VERIFYSERVICE_HOST"] = form['verifyservice_host']
        else:
            # It was disabled so the form field was not sent over
            tn_settings['TRANSNEXUS_VERIFYSERVICE_ENABLED'] = 0

        if len(tn_settings) != 0:
            updateConfig(settings, tn_settings, hot_reload=True)
            getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True

        return displayTransNexus()

    except WoocommerceError as ex:
        return render_template('license_required.html', msg=str(ex))
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/outboundroutes')
def displayOutboundRoutes():
    """
    Displaying of dr_rules table (outbound routes only)\n
    Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        rows = db.query(OutboundRoutes).filter(
            (OutboundRoutes.groupid == settings.FLT_OUTBOUND) |
            ((OutboundRoutes.groupid >= settings.FLT_LCR_MIN) &
             (OutboundRoutes.groupid < settings.FLT_FWD_MIN))).outerjoin(
            dSIPLCR, dSIPLCR.dr_groupid == OutboundRoutes.groupid).outerjoin(
            GatewayGroups, func.REPLACE(OutboundRoutes.gwlist, '#', '') == GatewayGroups.id).add_columns(
            dSIPLCR.from_prefix, dSIPLCR.cost, dSIPLCR.dr_groupid, OutboundRoutes.ruleid,
            OutboundRoutes.prefix, OutboundRoutes.routeid, func.REPLACE(OutboundRoutes.gwlist, '#', '').label('gwgroupid'),
            OutboundRoutes.timerec, OutboundRoutes.priority, OutboundRoutes.description,
            GatewayGroups.description.label('gwgroup_description'), GatewayGroups.gwlist)

        cgroups = db.query(GatewayGroups).filter(
            GatewayGroups.description.regexp_match(GatewayGroups.FILTER.CARRIER.value)
        ).all()

        # sort carrier groups by name
        cgroups.sort(key=lambda x: strFieldsToDict(x.description)['name'].lower())

        teleblock = {}
        teleblock["gw_enabled"] = settings.TELEBLOCK_GW_ENABLED
        teleblock["gw_ip"] = settings.TELEBLOCK_GW_IP
        teleblock["gw_port"] = settings.TELEBLOCK_GW_PORT
        teleblock["media_ip"] = settings.TELEBLOCK_MEDIA_IP
        teleblock["media_port"] = settings.TELEBLOCK_MEDIA_PORT

        return render_template('outboundroutes.html', rows=rows, cgroups=cgroups, teleblock=teleblock,
            custom_routes=getCustomRoutes())

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/outboundroutes', methods=['POST'])
def addUpateOutboundRoutes():
    """
    Adding and Updating dr_rules table (outbound routes only)\n
    Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        # get form data
        ruleid = form['ruleid'] if 'ruleid' in form and len(form['ruleid']) > 0 else None
        groupid = form['groupid'] if 'groupid' in form and len(form['groupid']) > 0 \
                                     and form['groupid'] != "None" else settings.FLT_OUTBOUND
        from_prefix = form['from_prefix'] if 'from_prefix' in form and len(form['from_prefix']) > 0 else None
        prefix = form['prefix'] if 'prefix' in form else ''
        timerec = form['timerec'] if 'timerec' in form else ''
        priority = int(form['priority']) if 'priority' in form and len(form['priority']) > 0 else 0
        routeid = form['routeid'] if 'routeid' in form else ''
        gwgroupid = form['gwgroupid'] if 'gwgroupid' in form and form['gwgroupid'] != "0" else ''
        description = 'name:{}'.format(form['name']) if 'name' in form else ''

        pattern = None
        gwlist = '#{}'.format(gwgroupid) if len(gwgroupid) > 0 else ''

        # Adding
        if not ruleid:
            # if len(from_prefix) > 0 and len(prefix) == 0 :
            #    return displayOutboundRoutes()
            if from_prefix is not None:
                print("from_prefix: {}".format(from_prefix))

                # Grab the lastest groupid and increment
                mlcr = db.query(dSIPLCR).filter((dSIPLCR.dr_groupid >= settings.FLT_LCR_MIN) &
                                                (dSIPLCR.dr_groupid < settings.FLT_FWD_MIN)).order_by(dSIPLCR.dr_groupid.desc()).first()
                db.commit()

                # Start LCR routes with a groupid in settings (default is 10000)
                if mlcr is None:
                    groupid = settings.FLT_LCR_MIN
                else:
                    groupid = int(mlcr.dr_groupid) + 1

                pattern = from_prefix + "-" + prefix

            OMap = OutboundRoutes(groupid=groupid, prefix=prefix, timerec=timerec, priority=priority,
                routeid=routeid, gwlist=gwlist, description=description)
            db.add(OMap)

            # Add the lcr map
            if pattern != None:
                OLCRMap = dSIPLCR(pattern, from_prefix, groupid)
                db.add(OLCRMap)

        # Updating
        else:
            # no from_prefix we can update outbound route and remove any LCR entries
            if from_prefix is None and prefix is not None:
                oldgroupid = groupid
                groupid = settings.FLT_OUTBOUND
                #if (groupid is None) or (groupid == "None"):
                #    groupid = settings.FLT_OUTBOUND

                # Convert the dr_rule back to a default carrier rule
                db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).update({
                    'prefix': prefix, 'groupid': groupid, 'timerec': timerec, 'priority': priority,
                    'routeid': routeid, 'gwlist': gwlist, 'description': description
                }, synchronize_session=False)

                # Delete from LCR table using the old group id
                d1 = db.query(dSIPLCR).filter(dSIPLCR.dr_groupid == oldgroupid)
                d1.delete(synchronize_session=False)

            # from_prefix given, we update outbound route and create/update LCR entry
            elif from_prefix is not None:

                # Setup pattern
                pattern = from_prefix + "-" + prefix

                # Check if pattern already exists
                exists = db.query(dSIPLCR).filter(dSIPLCR.pattern == pattern).scalar()
                if exists:
                    db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).update({
                        'prefix': prefix, 'groupid': groupid, 'timerec': timerec, 'priority': priority,
                        'routeid': routeid, 'gwlist': gwlist, 'description': description
                    }, synchronize_session=False)

                # Adding a From prefix to an existing To
                elif prefix is not None and groupid == settings.FLT_OUTBOUND:
                    # Create a new groupid
                    mlcr = db.query(dSIPLCR).filter((dSIPLCR.dr_groupid >= settings.FLT_LCR_MIN) &
                                                    (dSIPLCR.dr_groupid < settings.FLT_FWD_MIN)).order_by(dSIPLCR.dr_groupid.desc()).first()

                    # Start LCR routes with a groupid set in settings (default is 10000)
                    if mlcr is None:
                        groupid = settings.FLT_LCR_MIN
                    else:
                        groupid = int(mlcr.dr_groupid) + 1

                    # Setup new pattern
                    pattern = from_prefix + "-" + prefix

                    # Add the lcr map
                    if pattern != None:
                        OLCRMap = dSIPLCR(pattern, from_prefix, groupid)
                        db.add(OLCRMap)

                    db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).update({
                        'groupid': groupid, 'prefix': prefix, 'timerec': timerec, 'priority': priority,
                        'routeid': routeid, 'gwlist': gwlist, 'description': description
                    }, synchronize_session=False)

                # Update existing pattern
                elif (int(groupid) >= settings.FLT_LCR_MIN) and (int(groupid) < settings.FLT_FWD_MIN):
                    db.query(dSIPLCR).filter(dSIPLCR.dr_groupid == groupid).update({
                        'pattern': pattern, 'from_prefix': from_prefix})

                    # Update the dr_rules table
                    db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).update({
                        'prefix': prefix, 'groupid': groupid, 'timerec': timerec, 'priority': priority,
                        'routeid': routeid, 'gwlist': gwlist, 'description': description
                    }, synchronize_session=False)

            # no to/from_prefix remove any LCR entries and update outbound route
            # TODO: not sure how to correlate stale LCR entries without old from-prefix (ideally we match by id)
            else:
                # Update the dr_rules table
                db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).update({
                    'prefix': prefix, 'groupid': groupid, 'timerec': timerec, 'priority': priority,
                    'routeid': routeid, 'gwlist': gwlist, 'description': description
                }, synchronize_session=False)

        db.commit()
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayOutboundRoutes()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/outboundroutesdelete', methods=['POST'])
def deleteOutboundRoute():
    """
    Deleting of dr_rules table (outbound routes only)\n
    Supports rule definitions for Kamailio Drouting module\n
    Documentation: `Drouting module <https://kamailio.org/docs/modules/4.4.x/modules/drouting.html>`_
    """

    db = DummySession()

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        db = startSession()

        form = stripDictVals(request.form.to_dict())

        ruleid = form['ruleid']

        OMap = db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid).first()
        if OMap:
            d1 = db.query(dSIPLCR).filter(dSIPLCR.dr_groupid == OMap.groupid)
            d1.delete(synchronize_session=False)

        d = db.query(OutboundRoutes).filter(OutboundRoutes.ruleid == ruleid)
        d.delete(synchronize_session=False)

        db.commit()

        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        return displayOutboundRoutes()

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        error = "db"
        db.rollback()
        db.flush()
        return showError(type=error)
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        db.rollback()
        db.flush()
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        db.rollback()
        db.flush()
        return showError(type=error)
    finally:
        db.close()


@app.route('/stirshaken')
def displayStirShaken(msg=None):
    """
    Display TransNexus settings in view
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_STIRSHAKEN')
        if license_status == 0:
            return render_template('license_required.html', msg=None)

        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')

        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')

        if settings.STIR_SHAKEN_ENABLED == 1:
            toggle_checked = 'checked'
            options_hidden = 'hidden'
        else:
            toggle_checked = ''
            options_hidden = ''

        return render_template(
            'stirshaken.html',
            msg=msg,
            toggle_checked=toggle_checked,
            options_hidden=options_hidden
        )

    except WoocommerceError as ex:
        return render_template('license_required.html', msg=str(ex))
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/stirshaken', methods=['POST'])
def addUpdateStirShaken():
    """
    Update STIR/SHAKEN config file settings
    """

    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_STIRSHAKEN')
        if license_status == 0:
            return render_template('license_required.html', msg=None)

        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')

        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')

        form = stripDictVals(request.form.to_dict())

        # Update the STIR/SHAKEN settings
        ss_settings = {}
        if 'stir_shaken_enabled' in form:
            tmp = form.get('stir_shaken_enabled', 0)
            ss_settings["STIR_SHAKEN_ENABLED"] = 1 if tmp == "1" else 0
        else:
            ss_settings["STIR_SHAKEN_ENABLED"] = 0

        if 'stir_shaken_prefix_a' in form:
            ss_settings["STIR_SHAKEN_PREFIX_A"] = form.get('stir_shaken_prefix_a', '')
        if 'stir_shaken_prefix_b' in form:
            ss_settings["STIR_SHAKEN_PREFIX_B"] = form.get('stir_shaken_prefix_b', '')
        if 'stir_shaken_prefix_c' in form:
            ss_settings["STIR_SHAKEN_PREFIX_C"] = form.get('stir_shaken_prefix_c', '')
        if 'stir_shaken_prefix_invalid' in form:
            ss_settings["STIR_SHAKEN_PREFIX_INVALID"] = form.get('stir_shaken_prefix_invalid', '')
        if 'stir_shaken_block_invalid' in form:
            tmp = form.get('stir_shaken_block_invalid', 0)
            ss_settings["STIR_SHAKEN_BLOCK_INVALID"] = 1 if tmp == "on" else 0
        if 'stir_shaken_cert_url' in form:
            ss_settings["STIR_SHAKEN_CERT_URL"] = form.get('stir_shaken_cert_url', '')
        if 'stir_shaken_key_path' in form:
            ss_settings["STIR_SHAKEN_KEY_PATH"] = form.get('stir_shaken_key_path', '')

        if len(ss_settings) != 0:
            updateConfig(settings, ss_settings, hot_reload=True)
            getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True

        return displayStirShaken()

    except WoocommerceError as ex:
        return render_template('license_required.html', msg=str(ex))
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/upgrade')
@require_permissions(['dsip_admin'])
def displayUpgrade(msg=None):
    """
    Display Upgrade settings in view
    """

    try:
        if not session.get('logged_in'):
            return render_template('index.html', version=settings.VERSION)

        if (settings.DEBUG):
            debugEndpoint()

        license_status = getLicenseStatus(license_tag='DSIP_CORE')
        if license_status == 0:
            return render_template('license_required.html', msg=None)
        if license_status == 1:
            return render_template('license_required.html', msg='license is not valid, ensure your license is still active')
        if license_status == 2:
            return render_template('license_required.html', msg='license is associated with another machine, re-associate it with this machine first')

        # make sure we remove offset file when navigating to top level page
        if os.path.exists(UPGRADE_OFFSET):
            os.remove(UPGRADE_OFFSET)

        lookup_pending = False
        releases, lookup_error = None, None
        try:
            releases, lookup_error = UpdateUtils.get_supported_releases()
        except ReleaseLookupPending:
            # the page loads itself again until the lookup finished or failed
            lookup_pending = True

        upgrade_settings = {
            "current_version": settings.VERSION,
            # newest first
            "releases": [{'tag': x.tag, 'version': x.version, 'prerelease': x.prerelease} for x in reversed(releases or [])],
            "upgrade_ongoing": isRequestOngoing('upgrade'),
            "lookup_pending": lookup_pending,
            # the page does not load itself again, the lookup is tried again when the page is opened later
            "lookup_error": str(lookup_error) if lookup_error is not None else None
        }
        return render_template('upgrade.html', upgrade_settings=upgrade_settings, msg=msg)

    except WoocommerceError as ex:
        return render_template('license_required.html', msg=str(ex))
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


@app.route('/upgrade/start', methods=['POST'])
def startUpgrade():
    try:
        if not session.get('logged_in'):
            return redirect(url_for('index'))
        if not has_permissions(['dsip_admin']):
            raise http_exceptions.Forbidden('You do not have permission to upgrade dSIPRouter')

        if (settings.DEBUG):
            debugEndpoint()

        if getLicenseStatus(license_tag='DSIP_CORE') != 3:
            raise WoocommerceError('invalid license')

        if isRequestOngoing('upgrade'):
            raise http_exceptions.Conflict('an upgrade is already in progress')

        # only a release the installed version can be upgraded to is requested
        # the handler of the request checks the release again, against the repo set in the settings
        form = stripDictVals(request.form.to_dict())
        try:
            releases, lookup_error = UpdateUtils.get_supported_releases()
        except ReleaseLookupPending:
            raise http_exceptions.ServiceUnavailable('the available releases are being looked up, try again in a moment')
        # the releases of an earlier lookup are used when the last lookup failed, the upgrade checks the release again
        if releases is None:
            raise http_exceptions.ServiceUnavailable(f'could not retrieve the available releases: {lookup_error}')
        if form.get('release') not in [x.tag for x in releases]:
            raise http_exceptions.BadRequest('requested release is not available, refresh the page and try again')

        IO.loginfo("requesting upgrade to {}".format(form['release']))

        fileRequest('upgrade', form['release'])

        IO.loginfo("upgrade requested")

        return Response(), StatusCodes.HTTP_OK

    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


# format a message as a server sent event
# idea from: https://maxhalford.github.io/blog/flask-sse-no-deps/
# TODO: separate into SSE specific file
def formatSSE(data: str, event: str = None) -> str:
    msg = f'data: {data}\n\n'
    if event is not None:
        msg = f'event: {event}\n{msg}'
    return msg


# inspired by: https://gist.github.com/kapb14/87255efffa173bb76cf5c1ed9db1d047
# TODO: move to file handling
# TODO: figure out why the SSE are not being sent every 1 second as expected
def readLogChunk(log_file):
    while isRequestOngoing('upgrade'):
        try:
            lines = Pygtail(log_file, offset_file=UPGRADE_OFFSET).read()
            yield formatSSE(
                ansi_converter.convert(
                    lines,
                    full=False
                ).replace('\n', '<br>')
            )
        except:
            pass
        time.sleep(1)
    # process the reset of the lines
    try:
        lines = Pygtail(log_file, offset_file=UPGRADE_OFFSET).read()
        yield formatSSE(
            ansi_converter.convert(
                lines,
                full=False
            ).replace('\n', '<br>')
        )
    except:
        pass

def checkUpgradeStatus():
    while isRequestOngoing('upgrade'):
        yield formatSSE('1')
        time.sleep(30)
    if getUpgradeExitCode() == 0:
        # kamailio will be reloaded when dsiprouter is reloaded
        getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_reload_required'] = True
    yield formatSSE('0')


@app.route('/upgrade/status')
def getUpgradeStatus():
    try:
        if not session.get('logged_in'):
            return 'Unauthorized', 401
        if not has_permissions(['dsip_admin']):
            return 'Forbidden', StatusCodes.HTTP_FORBIDDEN

        if (settings.DEBUG):
            debugEndpoint()

        return Response(
            checkUpgradeStatus(),
            mimetype="text/event-stream",
            headers={
                'X-Accel-Buffering': 'no',
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive'
            },
        )

    except Exception as ex:
        debugException(ex)
        return 'Failed Checking Status', StatusCodes.HTTP_INTERNAL_SERVER_ERROR

@app.route('/upgrade/log')
def getUpgradeLog():
    try:
        if not session.get('logged_in'):
            return 'Unauthorized', 401
        if not has_permissions(['dsip_admin']):
            return 'Forbidden', StatusCodes.HTTP_FORBIDDEN

        if (settings.DEBUG):
            debugEndpoint()

        accept = request.headers.get('Accept', '').lower()
        if accept == 'text/event-stream':
            return Response(
                readLogChunk(UPGRADE_LOG),
                mimetype="text/event-stream",
                headers={
                    'X-Accel-Buffering': 'no',
                    'Cache-Control': 'no-cache',
                    'Connection': 'keep-alive'
                },
            )
        else:
            with open(UPGRADE_LOG, 'r') as f:
                return Response(
                    ansi_converter.convert(f.read(), full=False).replace('\n', '<br>'),
                    mimetype="text/html",
                )
    except FileNotFoundError:
        return 'File not found', 404
    except http_exceptions.HTTPException as ex:
        debugException(ex)
        return showError(type='http', code=ex.code, msg=ex.description)
    except Exception as ex:
        debugException(ex)
        error = "server"
        return showError(type=error)


# custom jinja filters
def yesOrNoFilter(list, field):
    if list == 1:
        return "Yes"
    else:
        return "No"


def noneFilter(list):
    if list is None:
        return ""
    else:
        return list


def attrFilter(s, attr, delims=(',', ':')):
    if s is None:
        return ''
    try:
        return dict(
            item.split(delims[1], maxsplit=1) for item in s.split(delims[0])
        )[attr]
    except:
        return ''


def domainTypeFilter(list):
    if list is None:
        return "Unknown"
    elif list == "0":
        return "Static"
    elif list == "1":
        return "Dynamic"
    elif list == "2":
        return "Static using Dispatcher"
    elif list == "3":
        return "MSTeams"
    else:
        return "Other"


def imgFilter(name):
    images_url = urllib.parse.urljoin(app.static_url_path, 'images')
    search_path = os.path.join(app.static_folder, 'images', name)
    filenames = glob.glob(search_path + '.*')
    if len(filenames) > 0:
        return urllib.parse.urljoin(images_url, filenames[0])
    else:
        return ""

# custom jinja context processors
@app.context_processor
def injectGlobals():
    state = getSharedMemoryDict(STATE_SHMEM_NAME)
    return {
        'settings': settings,
        'state': state,
        'licenseValid': lambda tag: getLicenseStatus(license_tag=tag),
        'licenseWarnings': getLicenseWarnings,
        'dynamicModules': dynamicModules,
        'user_groups': session.get('user_groups', [])
    }


# DEPRECATED: now done by dsiprouter.sh (CLI commands run by dsip-init.service), marked for removal in v0.80
# def getDynamicNetworkSettings():
#     """
#     Get the network settings depending on the state of NETWORK_MODE when called
#
#     :return:    network settings or empty dict
#     :rtype:     dict
#     """
#
#     if settings.NETWORK_MODE == 1:
#         return {}
#     elif settings.NETWORK_MODE == 2:
#         raise NotImplementedError()
#
#     int_ip = getInternalIP('4')
#     int_ip6 = getInternalIP('6')
#     int_net = getInternalCIDR('4')
#     int_net6 = getInternalCIDR('6')
#     int_fqdn = socket.getfqdn()
#     ext_ip = getExternalIP('4')
#     ext_ip6 = getExternalIP('6')
#     ext_fqdn = ipToHost(ext_ip)
#     if os.path.exists('/proc/net/if_inet6'):
#         try:
#             with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
#                 s.connect((int_ip6, 0))
#             ipv6_enabled = True
#         except:
#             ipv6_enabled = False
#     else:
#         ipv6_enabled = False
#
#     return {
#         'IPV6_ENABLED': ipv6_enabled,
#         'INTERNAL_IP_ADDR': int_ip if int_ip is not None else '',
#         'INTERNAL_IP_NET': int_net if int_net is not None else '',
#         'INTERNAL_IP6_ADDR': int_ip6 if int_ip6 is not None else '',
#         'INTERNAL_IP6_NET': int_net6 if int_net6 is not None else '',
#         'EXTERNAL_IP_ADDR': ext_ip if ext_ip is not None else int_ip if int_ip is not None else '',
#         'EXTERNAL_IP6_ADDR': ext_ip6 if ext_ip6 is not None else int_ip6 if int_ip6 is not None else '',
#         'EXTERNAL_FQDN': ext_fqdn if ext_fqdn is not None else int_fqdn if int_fqdn is not None else ''
#     }

# DEPRECATED: updating network settings portion of this function has moved to the CLI
#             marked for refactoring in v0.80 as shown below
#               def syncSettings(new_fields={}):

def syncSettings(new_fields={}, update_net=False):
    """
    Synchronize settings.py with shared mem / db

    :param new_fields:      fields to override when syncing
    :type new_fields:       dict
    :return:                None
    :rtype:                 None
    """

    try:
        # sync settings from settings.py
        if settings.LOAD_SETTINGS_FROM == 'file' or settings.DSIP_ID is None:
            # need to grab any changes on disk b4 merging
            reload(settings)

        # if DSIP_ID is not set, generate it
        if settings.DSIP_ID is None:
            with open('/etc/machine-id', 'r') as f:
                settings.DSIP_ID = Credentials.hashCreds(f.read().rstrip())

        # if HOMER_ID is not set, generate it
        if settings.HOMER_ID is None:
            with open('/etc/machine-id', 'r') as f:
                settings.HOMER_ID = int(Credentials.hashCreds(f.read().rstrip(), dklen=4)[0:8], 16)

        # sync settings from settings.py
        if settings.LOAD_SETTINGS_FROM == 'file':

            # format fields for DB
            fields = settingsToTableFormat(settings, updates=new_fields)

            # update the table
            updateDsipSettingsTable(fields)

            # revert db formatting
            fields = settingsTableToDict(fields)

        # sync settings from dsip_settings table
        elif settings.LOAD_SETTINGS_FROM == 'db':
            fields = getDsipSettingsTableAsDict(settings.DSIP_ID, updates=new_fields)

        # no configured storage device to sync settings to/from
        else:
            raise ValueError('invalid value for LOAD_SETTINGS_FROM, acceptable values: "file" or "db"')

        # update and reload settings file
        if len(fields) > 0:
            updateConfig(settings, fields, hot_reload=True)

    except sql_exceptions.SQLAlchemyError as ex:
        debugException(ex)
        IO.printerr('Could Not Update dsip_settings Database Table')
        raise

def sigHandler(signum=None, frame=None):
    """ Logic for trapped signals """
    # ignore SIGHUP
    if signum == signal.SIGHUP.value:
        IO.printwarn("Received SIGHUP.. ignoring signal")
        IO.logwarn("Received SIGHUP.. ignoring signal")
    # sync settings from db or file
    elif signum == signal.SIGUSR1.value:
        IO.printdbg("Received SIGUSR1 syncing settings from {}".format(settings.LOAD_SETTINGS_FROM))
        IO.logdbg("Received SIGUSR1 syncing settings from {}".format(settings.LOAD_SETTINGS_FROM))
        syncSettings()
    # sync settings from shared memory
    elif signum == signal.SIGUSR2.value:
        IO.printdbg("Received SIGUSR2 syncing settings from shared memory")
        IO.logdbg("Received SIGUSR2 syncing settings from shared memory")
        shared_settings = dict(getSharedMemoryDict(SETTINGS_SHMEM_NAME).items())
        syncSettings(shared_settings)
    # run teardown logic before exiting
    elif signum == signal.SIGINT.value:
        IO.printdbg("Received SIGINT tearing down services")
        IO.logdbg("Received SIGINT tearing down services")
        teardown()
        sys.exit(0)
    # run teardown logic before exiting
    elif signum == signal.SIGTERM.value:
        IO.printdbg("Received SIGTERM tearing down services")
        IO.logdbg("Received SIGTERM tearing down services")
        teardown()
        sys.exit(0)


def replaceAppLoggers(log_handler):
    """ Handle configuration of web server loggers """

    # close current log handlers
    for handler in copy(logging.getLogger('werkzeug').handlers):
        logging.getLogger('werkzeug').removeHandler(handler)
        handler.close()
    for handler in copy(logging.getLogger('sqlalchemy').handlers):
        logging.getLogger('sqlalchemy').removeHandler(handler)
        handler.close()

    # replace vanilla werkzeug and sqlalchemy log handler
    logging.getLogger('werkzeug').addHandler(log_handler)
    logging.getLogger('werkzeug').setLevel(settings.DSIP_LOG_LEVEL)
    logging.getLogger('sqlalchemy.engine').addHandler(log_handler)
    logging.getLogger('sqlalchemy.engine').setLevel(settings.DSIP_LOG_LEVEL)
    logging.getLogger('sqlalchemy.dialects').addHandler(log_handler)
    logging.getLogger('sqlalchemy.dialects').setLevel(settings.DSIP_LOG_LEVEL)
    logging.getLogger('sqlalchemy.pool').addHandler(log_handler)
    logging.getLogger('sqlalchemy.pool').setLevel(settings.DSIP_LOG_LEVEL)
    logging.getLogger('sqlalchemy.orm').addHandler(log_handler)
    logging.getLogger('sqlalchemy.orm').setLevel(settings.DSIP_LOG_LEVEL)


def intializeGlobalSettings():
    """
    Initialize global settings and make it accessible in shared memory

    :return:    None
    :rtype:     None
    """

    syncSettings()

    updated_settings = objToDict(settings)
    createSharedMemoryDict(updated_settings, name=SETTINGS_SHMEM_NAME)

    if settings.DEBUG:
        IO.printinfo(f'global settings initialized: {updated_settings}')


def intializeGlobalState(**state_updates):
    """
    Initialize global state and make it accessible in shared memory

    :param state_updates:  if passed in, the changes to make to the global state
    :return:    None
    :rtype:     None
    """

    # create/update the shared state file
    # if the state got corrupted throw it away and start fresh
    try:
        state = updatePersistentState({
            'dsip_reload_ongoing': False,
            'dsip_reload_required': False,
        })
    except json.JSONDecodeError:
        state = {}

    try:
        # license checks are always performed on startup, not loaded from state file
        bindLicensesToMachine(in_gui=True)
        licenses, failed = loadStoredLicenses()
        state['dsip_license_store'] = {lc.license_key: lc for lc in licenses}
        state['license_server_unreachable'] = len(failed) > 0
        # the last known state of the ones that failed to load is used until the next check
        recordLicenses(licenses, prune=True)
        for license_id, error in failed.items():
            IO.logerr('could not load the license {}: {}'.format(license_id, error))
    except Exception as ex:
        # the text of a request exception contains the license key
        IO.logerr('could not load the licenses: {}'.format(type(ex).__name__))
        # if we failed to contact the license server, allow startup, but warn user
        # TODO: maybe we should use the alerting toolbar to display this notification instead
        state['dsip_license_store'] = {}
        state['license_server_unreachable'] = True

    # these values are loaded from state file if it exists
    state['kam_reload_required'] = state.get('kam_reload_required', False)
    state['dsip_reload_required'] = state.get('dsip_reload_required', False)
    state['dsip_reload_ongoing'] = state.get('dsip_reload_ongoing', False)

    # after normal logic for loading state we do any overwrites passed in
    state.update(state_updates)

    createSharedMemoryDict(state, name=STATE_SHMEM_NAME)

    if settings.DEBUG:
        IO.printinfo(f'global state initialized: {state}')

def intializeAuthModules():
    global auth_modules

    for modname in settings.AUTH_MODULES.keys():
        # Use the Base Dir to specify the location of the plugin required for this domain
        spec = importlib.util.spec_from_file_location(
            f'auth.{modname}',
            f'{settings.DSIP_PROJECT_DIR}/gui/modules/api/auth/{modname}/interface.py'
        )
        auth_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auth_mod)
        auth_mod.initialize()
        auth_modules.append(auth_mod)


def initApp(flask_app):
    # trap signals we handle as soon as possible.
    # we do not want any allocated shared memory / DB connections / socket files hanging around on startup failure
    signal.signal(signal.SIGHUP, sigHandler)
    signal.signal(signal.SIGUSR1, sigHandler)
    signal.signal(signal.SIGUSR2, sigHandler)
    signal.signal(signal.SIGINT, sigHandler)
    signal.signal(signal.SIGTERM, sigHandler)

    # load the DB objects into memory
    global global_db_engine, global_session_loader
    global_db_engine, global_session_loader = createSessionObjects()
    # make sure we did not break the global naming contract with the database module
    assert DB_ENGINE_NAME in globals() and SESSION_LOADER_NAME in globals()

    # Setup the Flask session manager with a random secret key
    if settings.DSIP_SESSION_KEY is None:
        flask_app.secret_key = os.urandom(32)
    else:
        flask_app.secret_key = AES_CTR.decrypt(settings.DSIP_SESSION_KEY, decode=False)

    # Setup Flask timed url serializer
    flask_app.config['EMAIL_SALT'] = urandomChars()
    flask_app.config['TIMED_SERIALIZER'] = URLSafeTimedSerializer(flask_app.config["SECRET_KEY"])

   

    # Add jinja2 filters
    flask_app.jinja_env.filters["attrFilter"] = attrFilter
    flask_app.jinja_env.filters["yesOrNoFilter"] = yesOrNoFilter
    flask_app.jinja_env.filters["noneFilter"] = noneFilter
    flask_app.jinja_env.filters["imgFilter"] = imgFilter
    flask_app.jinja_env.filters["domainTypeFilter"] = domainTypeFilter

    # Add jinja2 functions (these must be independent from the context processor)
    flask_app.jinja_env.globals.update(zip=zip)
    flask_app.jinja_env.globals.update(jsonLoads=json.loads)

    # cache-busting token for static assets (file mtime) so browsers pick up
    # CSS/JS changes without a manual hard refresh; falls back to the app version
    _static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
    def staticAssetVersion(relpath):
        try:
            return str(int(os.path.getmtime(os.path.join(_static_dir, relpath))))
        except OSError:
            return settings.VERSION
    flask_app.jinja_env.globals.update(staticAssetVersion=staticAssetVersion)

    # Dynamically update settings
    intializeGlobalSettings()

    # configs depending on updated settings go here
    # DEPRECATED: flask_app.env is deprecated and only flask_app.debug will be used in the future, marked for removal in v0.80
    flask_app.env = "development" if settings.DEBUG else "production"
    flask_app.debug = settings.DEBUG

    # DEPRECATED: class interface changed and will be removed in Flask 2.3, marked for review in v0.80
    #             customize 'app.json_provider_class' or 'app.json' instead
    # Set flask JSON encoder
    flask_app.json_encoder = CreateEncoder()

    # Set session / cookie options
    flask_app.config.update(
        SESSION_PROTECTION='strong',
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        REMEMBER_COOKIE_SECURE=True,
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_DURATION=datetime.timedelta(minutes=settings.GUI_INACTIVE_TIMEOUT),
        PERMANENT_SESSION_LIFETIME=datetime.timedelta(minutes=settings.GUI_INACTIVE_TIMEOUT),
    )

    # Setup ProxyFix middleware
    flask_app = ProxyFix(flask_app, 1, 1, 1, 1, 1)

    # change umask to 660 before creating sockets
    # this allows members of the dsiprouter group access
    os.umask(~0o660 & 0o777)

    # remove sockets / PID file from previous runs (only possible on SIGKILL or system halt)
    if os.path.exists(settings.DSIP_UNIX_SOCK):
        os.remove(settings.DSIP_UNIX_SOCK)

    try:
        # Reload Kamailio with the settings from dSIPRouter settings config
        reloadKamailio()
    except http_exceptions.HTTPException as ex:
        IO.logerr(ex.description)
        # Initialize global variables and make sure user knows kamailio needs reloaded
        intializeGlobalState(kam_reload_required=True)
    else:
        # Initialize global variables based on persistent state
        intializeGlobalState()

    # Initialize authentication modules
    intializeAuthModules()

    # write out the main proc's PID
    with open(settings.DSIP_PID_FILE, 'w') as pidfd:
        pidfd.write(str(os.getpid()))

    # Start the Flask app server over the unix socket.
    bjoern.run(flask_app, 'unix:{}'.format(settings.DSIP_UNIX_SOCK), reuse_port=True)


def teardown():
    global global_db_engine

    try:
        setPersistentState(objToDict(globals))
    except:
        pass
    try:
        for auth_mod in auth_modules:
            auth_mod.teardown()
    except:
        pass
    try:
        getSharedMemoryDict(SETTINGS_SHMEM_NAME).unlink()
    except:
        pass
    try:
        getSharedMemoryDict(STATE_SHMEM_NAME).unlink()
    except:
        pass
    try:
        close_all_sessions()
    except:
        pass
    try:
        global_db_engine.dispose(close=True)
    except:
        pass
    try:
        os.remove(settings.DSIP_PID_FILE)
    except:
        pass


def main():
    try:
        # start the main proc here
        # from this point on shutdown is handled by signalling to the main proc
        initApp(app)
        # should not be reachable, we always exit with an exception or signal handler
        IO.printerr('a fatal logic error occurred, bypassing the signal handler')
        IO.logerr('a fatal logic error occurred, bypassing the signal handler')
        sys.exit(1)
    except SystemExit as ex:
        # normal exit, call underlying C-API with exit code
        if ex.code == 0:
            IO.printinfo('exited successfully')
            IO.loginfo('exited successfully')
            os._exit(0)
        # an exception bubbled up, allow caller to handler it
        raise


if __name__ == "__main__":
    main()
