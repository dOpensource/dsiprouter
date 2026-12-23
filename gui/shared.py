# make sure the generated source files are imported instead of the template ones
import sys
if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import os, re, json, socket, logging, traceback, inspect, ssl, configparser
from calendar import monthrange
from importlib import reload
from flask import request, render_template, make_response
from werkzeug.utils import escape
from werkzeug.urls import iri_to_uri
from sqlalchemy import exc as sql_exceptions
import settings


def isCertValid(hostname, externalip, port=5061):
    """ Returns true if the hostname has a valid cert"""

    result = {"tls_cert_valid": False, "tls_cert_details": "", "tls_error": ""}

    try:
        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=settings.DSIP_SSL_CA)
        context.load_cert_chain(certfile=settings.DSIP_SSL_CERT, keyfile=settings.DSIP_SSL_KEY)

        conn = context.wrap_socket(socket.socket(socket.AF_INET), server_hostname=hostname)
        conn.connect((externalip, port))
        # print("SSL established. Peer: {}".format(conn.getpeercert()))
        cert = conn.getpeercert()
        result['tls_cert_details'] = cert
        #ssl.match_hostname(cert, hostname)
        result['tls_cert_valid'] = True
        return result
    except Exception as ex:
        result['tls_error'] = str(ex)
        # Return valid even if the cert can't be validated.  We just want to validate
        # the ability to connect using the cert.
        return result

def objToDict(obj):
    """
    converts an arbitrary object to dict
    """
    if isinstance(obj, dict):
        return obj

    vals = []
    for attr in dir(obj):
        if attr.startswith('__'):
            continue
        val = getattr(obj, attr)
        if inspect.ismethod(val) or inspect.isfunction(val) or inspect.isbuiltin(val):
            continue
        vals.append((attr, val))
    return dict(vals)

def rowToDict(row):
    """
    converts sqlalchemy row object to python dict
    does not recurse through relationships
    tries table data, then _asdict() method, then objToDict()
    """
    d = {}

    if hasattr(row, '__table__'):
        for column in row.__table__.columns:
            d[column.name] = str(getattr(row, column.name))
    elif hasattr(row, '_asdict'):
        d = row._asdict()
    elif hasattr(row, '__dict__'):
        d = row.__dict__
        d.pop('_sa_instance_state', None)
    else:
        d = objToDict(row)

    return d

# TODO: we are letting these functions error out until the DB relations are refactored to support these delimiters
def strFieldsToDict(fields_str, delims=(',', ':')):
    return dict(
        item.split(delims[1], maxsplit=1) for item in fields_str.split(delims[0])
    )

def dictToStrFields(fields_dict, delims=(',', ':')):
    return delims[0].join(
        f'{k}{delims[1]}{v}' for k, v in fields_dict.items()
    )

def updateConfig(config_obj, field_dict, hot_reload=False):
    """
    Update a python config module
    :param config_obj:
    :param field_dict:
    :return:
    """
    config_file = "<no filepath available>"
    try:
        config_file = config_obj.__file__

        with open(config_file, 'r+') as config:
            config_str = config.read()
            for key, val in field_dict.items():
                regex = r"^(?!#)(?:" + re.escape(key) + \
                        r")[ \t]*=[ \t]*(?:\w+\(.*\)[ \t\v]*$|[\w\d\.]+[ \t]*$|\{.*\}|\[.*\][ \t]*$|\(.*\)[ \t]*$|b?\"\"\".*\"\"\"[ \t]*$|b?'''.*'''[ \v]*$|b?\".*\"[ \t]*$|b?'.*')"
                replace_str = "{} = {}".format(key, repr(val))
                config_str = re.sub(regex, replace_str, config_str, flags=re.MULTILINE)

            config.seek(0)
            config.write(config_str)
            config.truncate()

        if hot_reload:
            globals()[config_obj.__name__] = reload(config_obj)
    except:
        IO.logerr('Problem updating the {0} configuration file'.format(config_file))

def stripDictVals(d):
    for key, val in d.items():
        if isinstance(val, str):
            d[key] = val.strip()
        elif isinstance(val, int):
            d[key] = int(str(val).strip())
    return d

def getCustomRoutes():
    """ Return custom kamailio routes from config file """
    custom_routes = []
    with open(settings.KAM_CFG_PATH, 'rb') as kamcfg_file:
        kamcfg_bytes = kamcfg_file.read()

        regex = rb'''CUSTOM_ROUTING_START.*CUSTOM_ROUTING_END'''
        custom_routes_bytes = re.search(regex, kamcfg_bytes, flags=re.MULTILINE | re.DOTALL).group(0)

        regex = rb'''^route\[(\w+)\]'''
        matches = re.finditer(regex, custom_routes_bytes, flags=re.MULTILINE)

        for matchnum, match in enumerate(matches):
            if len(match.groups()) > 0:
                custom_routes.append(match.group(1).decode('utf-8'))

    return custom_routes

def monthdelta(dt, delta):
    """ Return dt with a delta month change (neg or pos) """
    m, y = (dt.month + delta) % 12, dt.year + (dt.month + delta - 1) // 12
    if m == 0:
        m = 12
    d = min(dt.day, monthrange(y, m)[1])
    return dt.replace(day=d, month=m, year=y)

# modified method from Python cookbook, #475186
def supportsColor(stream):
    """ Return True if terminal supports ASCII color codes  """
    if not hasattr(stream, "isatty") or not stream.isatty():
        # auto color only on TTYs
        return False
    try:
        import curses
        curses.setupterm()
        return curses.tigetnum("colors") > 2
    except:
        # guess false in case of error
        return False

class IO():
    """ Contains static methods for handling i/o operations """

    if supportsColor(sys.stdout):
        @staticmethod
        def printerr(message):
            print('\x1b[1;31m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def printinfo(message):
            print('\x1b[1;32m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def printwarn(message):
            print('\x1b[1;33m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def printdbg(message):
            print('\x1b[1;34m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def printbold(message):
            print('\x1b[1;37m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def logcrit(message):
            logging.getLogger().log(logging.CRITICAL, '\x1b[1;31m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def logerr(message):
            logging.getLogger().log(logging.ERROR, '\x1b[1;31m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def loginfo(message):
            logging.getLogger().log(logging.INFO, '\x1b[1;32m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def logwarn(message):
            logging.getLogger().log(logging.WARNING, '\x1b[1;33m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def logdbg(message):
            logging.getLogger().log(logging.DEBUG, '\x1b[1;34m' + str(message).strip() + '\x1b[0m')

        @staticmethod
        def lognolvl(message):
            logging.getLogger().log(logging.NOTSET, '\x1b[1;37m' + str(message).strip() + '\x1b[0m')

    else:
        @staticmethod
        def printerr(message):
            print(str(message).strip())

        @staticmethod
        def printinfo(message):
            print(str(message).strip())

        @staticmethod
        def printwarn(message):
            print(str(message).strip())

        @staticmethod
        def printdbg(message):
            print(str(message).strip())

        @staticmethod
        def printbold(message):
            print(str(message).strip())

        @staticmethod
        def logcrit(message):
            logging.getLogger().log(logging.CRITICAL, str(message).strip())

        @staticmethod
        def logerr(message):
            logging.getLogger().log(logging.ERROR, str(message).strip())

        @staticmethod
        def loginfo(message):
            logging.getLogger().log(logging.INFO, str(message).strip())

        @staticmethod
        def logwarn(message):
            logging.getLogger().log(logging.WARNING, str(message).strip())

        @staticmethod
        def logdbg(message):
            logging.getLogger().log(logging.DEBUG, str(message).strip())

        @staticmethod
        def lognolvl(message):
            logging.getLogger().log(logging.NOTSET, str(message).strip())

def debugException(ex=None, log_ex=True, print_ex=True, showstack=True):
    """
    Debugging of an exception: print and/or log frame and/or stacktrace
    :param ex:          The exception object
    :param log_ex:      True | False
    :param print_ex:    True | False
    :param showstack:   True | False
    """

    # get basic info and the stack
    exc_type, exc_value, exc_tb = sys.exc_info()

    text = "((( EXCEPTION )))\n[CLASS]: {}\n[VALUE]: {}\n".format(exc_type, exc_value)
    # get detailed exception info
    if ex is None:
        ex = exc_value
    for k, v in vars(ex).items():
        # DB errors keep the parameters of the statement here, those contain passwords
        if k == 'params':
            continue
        text += "[{}]: {}\n".format(k.upper(), str(v))

    # determine how far we trace it back
    tb_list = None
    if showstack:
        tb_list = traceback.extract_tb(exc_tb)
    else:
        tb_list = traceback.extract_tb(exc_tb, limit=1)

    # ensure a backtrace exists first
    if tb_list is not None and len(tb_list) > 0:
        text += "((( BACKTRACE )))\n"

        for tb_info in tb_list:
            filename, linenum, funcname, source = tb_info

            if funcname != '<module>':
                funcname = funcname + '()'
            text += "[FILE]: {}\n[LINE NUM]: {}\n[FUNCTION]: {}\n[SOURCE]: {}\n".format(filename, linenum, funcname,
                source)
    if log_ex:
        IO.logerr(text)
    if print_ex:
        IO.printerr(text)

def redactSecrets(data):
    """
    Replace the values of fields that hold a secret, to make request data safe to print / log

    :param data:    data to redact, dicts and lists are searched recursively
    :type data:     Any
    :return:        copy of the data without secrets
    :rtype:         Any
    """

    if isinstance(data, dict):
        return {
            k: '<redacted>' if re.search(r'pass|pwd|secret|token|key|auth$|authorization|cookie|^value$', str(k), re.IGNORECASE)
                and not isinstance(v, dict) else redactSecrets(v) for k, v in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redactSecrets(v) for v in data]
    return data

def debugEndpoint(log_out=True, print_out=True, **kwargs):
    """
    Debug an endpoint\n
    Must be run within request context

    :param log_out:       True | False
    :param print_out:     True | False
    :param kwargs:        Any args to print / log (<key=value> key word pairs)
    """

    calling_chain = []

    frame = sys._getframe().f_back if sys._getframe().f_back is not None else sys._getframe()
    # parent module
    if hasattr(frame.f_code, 'co_filename'):
        calling_chain.append(os.path.abspath(frame.f_code.co_filename))
    # parent class
    if 'self' in frame.f_locals:
        calling_chain.append(frame.f_locals["self"].__class__)
    else:
        for k, v in frame.f_globals.items():
            if not k.startswith('__') and frame.f_code.co_name in dir(v):
                calling_chain.append(k)
                break
    # parent func
    if frame.f_code.co_name != '<module>':
        calling_chain.append(frame.f_code.co_name)

    text = "((( [DEBUG ENDPOINT]: {} )))\n".format(' -> '.join(calling_chain))
    text += '\n'.join((
        '{}: {}'.format('accept_charsets', str(request.accept_charsets).strip()),
        '{}: {}'.format('accept_encodings', str(request.accept_encodings).strip()),
        '{}: {}'.format('accept_languages', str(request.accept_languages).strip()),
        '{}: {}'.format('accept_mimetypes', str(request.accept_mimetypes).strip()),
        '{}: {}'.format('access_control_request_headers', str(request.access_control_request_headers).strip()),
        '{}: {}'.format('access_control_request_method', str(request.access_control_request_method).strip()),
        '{}: {}'.format('access_route', str(request.access_route).strip()),
        '{}: {}'.format('args', str(redactSecrets(request.args.to_dict(flat=False))).strip()),
        '{}: {}'.format('base_url', str(request.base_url).strip()),
        '{}: {}'.format('blueprint', str(request.blueprint).strip()),
        '{}: {}'.format('cache_control', str(request.cache_control).strip()),
        '{}: {}'.format('charset', str(request.charset).strip()),
        '{}: {}'.format('content_encoding', str(request.content_encoding).strip()),
        '{}: {}'.format('content_length', str(request.content_length).strip()),
        '{}: {}'.format('content_md5', str(request.content_md5).strip()),
        '{}: {}'.format('content_type', str(request.content_type).strip()),
        '{}: {}'.format('cookies', str(list(request.cookies)).strip()),
        '{}: {}'.format('files', str(request.files).strip()),
        '{}: {}'.format('form', str(redactSecrets(request.form.to_dict(flat=False))).strip()),
        '{}: {}'.format('headers', str(redactSecrets(dict(request.headers))).strip()),
        '{}: {}'.format('json', str(redactSecrets(request.get_json(force=True, silent=True))).strip()),
        '{}: {}'.format('method', str(request.method).strip()),
        '{}: {}'.format('referrer', str(request.referrer).strip()),
        '{}: {}'.format('remote_addr', str(request.remote_addr).strip()),
        '{}: {}'.format('remote_user', str(request.remote_user).strip()),
        '{}: {}'.format('user_agent', str(request.user_agent).strip()),
        '{}: {}'.format('values', str(redactSecrets(request.values.to_dict(flat=False))).strip()),
        '{}: {}'.format('view_args', str(request.view_args).strip()),
    ))

    if len(kwargs) > 0:
        for k, v in sorted(kwargs):
            text += "{}: {}\n".format(k, str(v).strip())

    if log_out:
        IO.logdbg(text)

    if print_out:
        IO.printdbg(text)

def allowed_file(filename, ALLOWED_EXTENSIONS={'csv', 'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif'}):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def showError(type="", code=None, msg=None):
    code = int(code) if code is not None else StatusCodes.HTTP_INTERNAL_SERVER_ERROR
    return render_template('error.html', type=type, msg=msg), code

def redirectCustom(location, *render_args, code=302, response_cb=None, force_redirect=False):
    """
    =======
    Summary
    =======

    Combines functionality of :func:`werkzeug.utils.redirect` with :func:`flask.templating.render_template`
    to allow for virtual redirection to an endpoint with any HTTP status code.\n

    =========
    Use Cases
    =========

    1. render template at a custom url (doesn't have to be an endpoint)

        def index():
            return redirectCustom('http://localhost:5000/notfound', render_template('not_found.html'), code=404)

        def index():
            html = '<h1>Are you lost {{ username }}?</h1>'
            return redirectCustom(url_for('notfound'), render_template_string(html), username='john', code=404)

    2. customizing the response before sending to the client

        def index():
            def addAuthHeaders(response):
                response.headers['Access-Control-Allow-Origin' = '*'
                response.headers['Access-Control-Allow-Headers'] = 'origin, x-requested-with, content-type'
                response.headers['Access-Control-Allow-Methods'] = 'PUT, GET, POST, DELETE, OPTIONS'
            return redirectCustom(url_for('login'), render_template('login_custom.html'), code=403, response_cb=addAuthHeaders)

    3. redirecting with a custom HTTP status code (normally restricted to 300's)

        def index():
            return redirectCustom(url_for('http://localhost:5000/error'), showError())

    4. forcing redirection when client normally would ignore location header

        def index():
            return redirectCustom(url_for(showError), showError(), code=500, force_redirect=True)


    :note: the endpoint logic is only executed when a the view function is passed in render_args
    :param location: the location the response should virtually redirect to
    :param render_args: the return value from a view / template rendering function
    :param code: the return HTTP status code, defaults to 302 like a normal redirect
    :param response_cb: callback function taking :class:`werkzeug.wrappers.Response` object as arg and returning edited response
    :param force_redirect: whether to force redirection on client, only needed when client ignores location header
    :return: client viewable :class:`werkzeug.wrappers.Response` object
    """

    display_location = escape(location)
    if isinstance(location, str):
        # Safe conversion as stated in :func:`werkzeug.utils.redirect`
        location = iri_to_uri(location, safe_conversion=True)

    # create a response object, from rendered data (accepts None)
    response = make_response(*render_args)

    # if no render_args given fill response with default redirect html
    if len(render_args) <= 0:
        response.response = '<!DOCTYPE HTML">\n' \
                            '<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; URL={location}">' \
                            '<title>Redirecting</title></head>\n' \
                            '<body><script type="text/javascript">window.location.href={location};</script></body></html>' if force_redirect else \
            '<body><h1>Redirecting...</h1>\n' \
            '<p>You should be redirected automatically to target URL: ' \
            '<a href="{location}">{display_location}</a>.  If not click the link.</p></body></html>' \
                .format(location=escape(location), display_location=display_location)

        response.mimetype = 'text/html'

    # customize response if needed
    if response_cb is not None:
        response = response_cb(response)

    # override return code if set from render args
    # if len(render_args) == 3:
    response.status = code

    # change response location
    response.headers['Location'] = location

    return response

def getRequestData():
    """
    Get data from request formatted as dict\n
    Must be run within request context

    -----

    The following data formats are supported:

    - multipart forms
    - url encoded forms
    - JSON body

    :return:        request data
    :rtype:         dict
    """

    # Initialize empty data dict
    data = {}

    # Add form data or JSON data to data dict
    content_type = str.lower(request.headers.get('Content-Type', ''))
    if 'multipart/form-data' in content_type:
        data = request.form.to_dict(flat=False)
    elif 'application/x-www-form-urlencoded' in content_type:
        data = request.form.to_dict(flat=False)
    elif 'application/json' in content_type:
        data = request.get_json()
    else:
        data = request.get_json(force=True, silent=True)

    # Add the request args (query string) to data dict
    if data is None:
        data = request.args.to_dict(flat=False)
    else:
        data = data | request.args.to_dict(flat=False)

    # fix data if client is sloppy (http_async_client)
    if request.headers.get('User-Agent') == 'http_async_client':
        data = json.loads(list(data)[0])


    return data

def unallowed_settings():
    """
    Returns a list of settings that should not be modified via the API
    :return: list of setting names
    :rtype: list
    """
    return [
        'FLT_',
        'TELEBLOCK_',
        'DSIP_LICENSE_STORE',
        'DSIP_SESSION_KEY',
        'CLOUD_PLATFORM',
        'TRANSNEXUS_',
        'STIR_SHAKEN_',
        'MSTEAMS_',
        'VERSION',  
    ]

def getAllowedSettings(settings_data):

    clean_settings_data = {}
    # Get rid of unallowed settings
    for key in settings_data:
        key_allowed = True
        for item in unallowed_settings():
            if key.startswith(item):
                print(key + " is " + str(type(settings_data[key])) + ", not allowed, skipping")
                key_allowed = False
                break
        if key_allowed:
            if type(settings_data[key]) in (int, float, str, bool):
                clean_settings_data[key] = settings_data[key]   
            else:
                print(key + " is " + str(type(settings_data[key])) + ", skipping")    
    
    return clean_settings_data

def updateDsipLocalSettingsFromDict(field_dict, hot_reload=False):
    """
    Update local-only settings from a dict
    :param field_dict:
    :return:
    """

    CONFIG_FILE_PATH = "/etc/dsiprouter/gui/settings.py"
    config = configparser.ConfigParser()
    config.read(CONFIG_FILE_PATH)
    
    for key, val in field_dict.items():
        if hasattr(settings, key):
            config.set('DEFAULT', key, val) 
    
    with open(CONFIG_FILE_PATH, 'w') as configfile:
        config.write(configfile)    

class StatusCodes():
    """
    Namespace for descriptive status codes, for code readability

    -- HTTP Status Codes --
    Original Idea From: `flask_api <https://www.flaskapi.org/>`_
    :ref RFC2616: http://www.w3.org/Protocols/rfc2616/rfc2616-sec10.html
    :ref RFC6585: http://tools.ietf.org/html/rfc6585

    ... examples of possible future sections ...
    -- MYSQL Error Codes --
    -- SERVER Status Codes --
    -- KAMAILIO Error Codes --
    -- RTPENGINE Error Codes --
    """

    HTTP_CONTINUE = 100
    HTTP_SWITCHING_PROTOCOLS = 101
    HTTP_OK = 200
    HTTP_CREATED = 201
    HTTP_ACCEPTED = 202
    HTTP_NON_AUTHORITATIVE_INFORMATION = 203
    HTTP_NO_CONTENT = 204
    HTTP_RESET_CONTENT = 205
    HTTP_PARTIAL_CONTENT = 206
    HTTP_MULTI_STATUS = 207
    HTTP_MULTIPLE_CHOICES = 300
    HTTP_MOVED_PERMANENTLY = 301
    HTTP_FOUND = 302
    HTTP_SEE_OTHER = 303
    HTTP_NOT_MODIFIED = 304
    HTTP_USE_PROXY = 305
    HTTP_RESERVED = 306
    HTTP_TEMPORARY_REDIRECT = 307
    HTTP_PERMANENT_REDIRECT = 308
    HTTP_BAD_REQUEST = 400
    HTTP_UNAUTHORIZED = 401
    HTTP_PAYMENT_REQUIRED = 402
    HTTP_FORBIDDEN = 403
    HTTP_NOT_FOUND = 404
    HTTP_METHOD_NOT_ALLOWED = 405
    HTTP_NOT_ACCEPTABLE = 406
    HTTP_PROXY_AUTHENTICATION_REQUIRED = 407
    HTTP_REQUEST_TIMEOUT = 408
    HTTP_CONFLICT = 409
    HTTP_GONE = 410
    HTTP_LENGTH_REQUIRED = 411
    HTTP_PRECONDITION_FAILED = 412
    HTTP_REQUEST_ENTITY_TOO_LARGE = 413
    HTTP_REQUEST_URI_TOO_LONG = 414
    HTTP_UNSUPPORTED_MEDIA_TYPE = 415
    HTTP_REQUESTED_RANGE_NOT_SATISFIABLE = 416
    HTTP_EXPECTATION_FAILED = 417
    HTTP_PRECONDITION_REQUIRED = 428
    HTTP_TOO_MANY_REQUESTS = 429
    HTTP_REQUEST_HEADER_FIELDS_TOO_LARGE = 431
    HTTP_CONNECTION_CLOSED_WITHOUT_RESPONSE = 444
    HTTP_INTERNAL_SERVER_ERROR = 500
    HTTP_NOT_IMPLEMENTED = 501
    HTTP_BAD_GATEWAY = 502
    HTTP_SERVICE_UNAVAILABLE = 503
    HTTP_GATEWAY_TIMEOUT = 504
    HTTP_HTTP_VERSION_NOT_SUPPORTED = 505
    HTTP_LOOP_DETECTED = 508
    HTTP_NOT_EXTENDED = 510
    HTTP_NETWORK_AUTHENTICATION_REQUIRED = 511


#   -- Kamailio UAC Registration Status Codes -- 
    UAC_REG_DISABLED = 1
    UAC_REG_INPROGRESS = 2
    UAC_REG_SUCCEEDED= 4
    UAC_REG_INPROGRESS_WITH_AUTH = 8
    UAC_REG_INITIATED = 16
    
    
