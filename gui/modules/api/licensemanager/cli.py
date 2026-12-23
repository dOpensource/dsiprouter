# TODO: this is an ugly implementation but better than inline python in the shell script
#       marked for refactoring in v0.80

import csv, os, sys
DSIP_PROJECT_DIR = os.environ.get('DSIP_PROJECT_DIR', '/opt/dsiprouter')
DSIP_SYSTEM_CONFIG_DIR = os.environ.get('DSIP_SYSTEM_CONFIG_DIR', '/etc/dsiprouter')
sys.path = [
    f'{DSIP_SYSTEM_CONFIG_DIR}/gui',
    f'{DSIP_PROJECT_DIR}/gui',
    f'{DSIP_PROJECT_DIR}/gui/modules/api/licensemanager'
] + sys.path[1:]
if __name__ == '__main__':
    __package__ = 'modules.api.licensemanager'
import settings
from shared import IO
from util.ipc import sendSyncSettingsSignal
from .classes import WoocommerceLicense
from .functions import getLicenseStatus, getLicenseWarnings, licenseDictToStateDict, loadStoredLicenses, searchLicenses, \
    addToLicenseStore, removeFromLicenseStore, resetUnlicensedSettings

def main():
    args = sys.argv[1:]

    if len(args) == 0:
        sys.exit(unknownCmd())

    sub_cmd = args.pop(0)

    if sub_cmd == '-retrieve':
        sys.exit(cmdRetrieve(args))
    if sub_cmd == '-list':
        sys.exit(cmdList(args))
    if sub_cmd == '-activate':
        sys.exit(cmdActivate(args))
    if sub_cmd == '-import':
        sys.exit(cmdImport(args))
    if sub_cmd == '-deactivate':
        sys.exit(cmdDeactivate(args))
    if sub_cmd == '-clear':
        sys.exit(cmdClear(args))
    if sub_cmd == '-release':
        sys.exit(cmdRelease(args))
    if sub_cmd == '-check':
        sys.exit(cmdCheck(args))
    sys.exit(unknownCmd())

def cmdRetrieve(args):
    if len(args) != 1:
        sys.exit(unknownCmd())
    if args[0][:4] == 'tag=':
        key = None
        tag = args[0][4:]
    else:
        key = args[0]
        tag = None

    if isDsiprouterRunning():
        result = searchLicenses(license_key=key, license_tag=tag)
    else:
        result = searchLicenses(
            license_key=key,
            license_tag=tag,
            state_dict=licenseDictToStateDict(settings.DSIP_LICENSE_STORE)
        )

    if len(result) == 0:
        IO.printwarn('license(s) does not exist on this system')
        return 1

    output_data = []
    for license in result:
        data = dict(license)
        data['tags'] = ','.join(data['tags'])
        output_data.append(data)
    fields = ['id', 'tags', 'expires', 'active', 'valid', 'license_key']
    tsv = csv.DictWriter(sys.stdout, delimiter='\t', quoting=csv.QUOTE_NONE, fieldnames=fields)
    tsv.writeheader()
    for row in output_data:
        tsv.writerow(row)

    return 0

def cmdList(args):
    if len(args) != 0:
        sys.exit(unknownCmd())

    if isDsiprouterRunning():
        result = searchLicenses()
    else:
        result = searchLicenses(state_dict=licenseDictToStateDict(settings.DSIP_LICENSE_STORE))

    output_data = []
    for license in result:
        data = dict(license)
        data['tags'] = ','.join(data['tags'])
        output_data.append(data)
    fields = ['id', 'tags', 'expires', 'active', 'valid', 'license_key']
    tsv = csv.DictWriter(sys.stdout, delimiter='\t', quoting=csv.QUOTE_NONE, fieldnames=fields)
    tsv.writeheader()
    for row in output_data:
        tsv.writerow(row)

    return 0

def syncRunningGui():
    # only signal after the last change, the GUI writes the settings it loaded back to disk
    try:
        sendSyncSettingsSignal()
    except (OSError, ValueError) as ex:
        IO.printwarn(f'could not signal dSIPRouter to load the changed licenses: {ex}')

def removeLicenses(licenses, state_dict):
    tags = set()
    try:
        for license in licenses:
            released = license.release()
            if not released and license.machine_match and license.activated:
                IO.printwarn(f'the activation of this server for the license #{license.id} is not known, contact support to release it')
            try:
                removeFromLicenseStore(license, state_dict=state_dict)
            except:
                if released:
                    license.activate()
                raise
            tags.update(license.tags)
    finally:
        # licenses removed before a failure are handled as well
        if resetUnlicensedSettings(tags, state_dict=state_dict):
            IO.printwarn('settings without a valid license were disabled, reload kamailio to apply the change')
        if state_dict is None:
            syncRunningGui()

def parseMoveOption(args):
    """
    Remove the option to move a license from the arguments: -move or -move=<activation id>
    """
    move, activation_id = False, None
    for arg in [x for x in args if x == '-move' or x[:6] == '-move=']:
        args.remove(arg)
        move = True
        if len(arg) > 5:
            if not arg[6:].isdecimal():
                sys.exit(unknownCmd())
            activation_id = int(arg[6:])
    return {'move': move, 'activation_id': activation_id}

def cmdActivate(args):
    move = parseMoveOption(args)
    if len(args) != 1:
        sys.exit(unknownCmd())
    key = args[0]

    if isDsiprouterRunning():
        state_dict = None
        matches = searchLicenses(license_key=key)
    else:
        state_dict = {lc.license_key: lc for lc in loadStoredLicenses()[0]}
        matches = searchLicenses(license_key=key, state_dict=state_dict)
    if len(matches) == 0:
        license = WoocommerceLicense(license_key=key)
    else:
        license = matches[0]

    activated = license.activateHere(**move)
    try:
        addToLicenseStore(license, state_dict=state_dict)
    except:
        if activated and len(matches) == 0:
            license.release()
        raise
    if state_dict is None:
        syncRunningGui()

    IO.printinfo('license successfully activated')
    return 0

def cmdImport(args):
    move = parseMoveOption(args)
    if len(args) != 1 or move['activation_id'] is not None:
        sys.exit(unknownCmd())

    dsip_runnning = isDsiprouterRunning()
    if dsip_runnning:
        state_dict = None
    else:
        state_dict = {lc.license_key: lc for lc in loadStoredLicenses()[0]}

    # the keys are read from stdin when the file is given as "-"
    with (sys.stdin if args[0] == '-' else open(args[0], 'r')) as fp:
        license_keys = [line.strip() for line in fp]

    try:
        for license_key in license_keys:
            if dsip_runnning:
                matches = searchLicenses(license_key=license_key)
            else:
                matches = searchLicenses(license_key=license_key, state_dict=state_dict)
            if len(matches) == 0:
                license = WoocommerceLicense(license_key=license_key)
            else:
                license = matches[0]

            activated = license.activateHere(**move)
            try:
                addToLicenseStore(license, state_dict)
            except:
                if activated and len(matches) == 0:
                    license.release()
                raise
    finally:
        if dsip_runnning:
            syncRunningGui()

    IO.printinfo('license(s) successfully activated')
    return 0

def cmdDeactivate(args):
    if len(args) != 1:
        sys.exit(unknownCmd())
    if args[0][:4] == 'tag=':
        key = None
        tag = args[0][4:]
    else:
        key = args[0]
        tag = None

    dsip_runnning = isDsiprouterRunning()
    if dsip_runnning:
        state_dict = None
    else:
        state_dict = licenseDictToStateDict(settings.DSIP_LICENSE_STORE)

    if dsip_runnning:
        result = searchLicenses(license_key=key, license_tag=tag)
    else:
        result = searchLicenses(license_key=key, license_tag=tag, state_dict=state_dict)

    if len(result) == 0:
        IO.printwarn('license(s) does not exist on this system')
        return 1

    removeLicenses(result, state_dict)

    IO.printinfo('license(s) successfully deactivated')
    return 0

def cmdClear(args):
    if len(args) != 0:
        sys.exit(unknownCmd())

    dsip_runnning = isDsiprouterRunning()
    if dsip_runnning:
        state_dict = None
    else:
        state_dict = licenseDictToStateDict(settings.DSIP_LICENSE_STORE)

    if dsip_runnning:
        result = searchLicenses()
    else:
        result = searchLicenses(state_dict=state_dict)

    if len(result) == 0:
        IO.printwarn('no licenses exist on this system')
        return 0

    removeLicenses(result, state_dict)

    IO.printinfo('all system licenses successfully deactivated')
    return 0

def cmdRelease(args):
    """
    Release the licenses before dSIPRouter is uninstalled, the settings are not changed and all licenses are tried
    """
    if len(args) != 0:
        sys.exit(unknownCmd())

    licenses, failed = loadStoredLicenses()
    for license in licenses:
        try:
            if not license.release() and license.machine_match and license.activated:
                failed[str(license.id)] = 'the activation of this server is not known'
        except Exception as ex:
            failed[str(license.id)] = type(ex).__name__
    if len(failed) > 0:
        IO.printwarn('license(s) that could not be deactivated: {}'.format(
            ', '.join('#{} ({})'.format(license_id, error) for license_id, error in failed.items())
        ))
        return 1
    if len(licenses) > 0:
        IO.printinfo('all system licenses successfully deactivated')
    return 0

def cmdCheck(args):
    if len(args) != 1:
        sys.exit(unknownCmd())
    if args[0][:4] == 'tag=':
        key = None
        tag = args[0][4:]
    else:
        key = args[0]
        tag = None

    # the status of a tag is read from the last known state of the licenses
    if tag is not None or isDsiprouterRunning():
        status = getLicenseStatus(license_key=key, license_tag=tag)
    else:
        state_dict = licenseDictToStateDict(settings.DSIP_LICENSE_STORE)
        status = getLicenseStatus(license_key=key, license_tag=tag, state_dict=state_dict)

    if status == 0:
        IO.printwarn('license does not exist on this system')
        return 1
    if status == 1:
        IO.printwarn('license is present but not active')
        return 1
    if status == 2:
        IO.printwarn('license is present but associated with another machine')
        return 1
    if status == 3:
        IO.printinfo('license is present and active')
        for warning in getLicenseWarnings():
            if warning['time'] is not None and tag in (None, warning['tag']):
                IO.printwarn('the license could not be confirmed, {} will be turned off on {}'.format(
                    warning['name'], warning['time'].replace(microsecond=0)
                ))
        return 0
    IO.printerr('unable to determine status of license')
    return 1

def unknownCmd():
    IO.printerr(f'{sys.argv[0]}: Invalid arguments provided')
    return 1

def isDsiprouterRunning():
    return os.waitstatus_to_exitcode(os.system('systemctl is-active -q dsiprouter')) == 0

def handleFatalException(ex_type, ex_value, ex_tb):
    IO.printerr('A fatal error occurred')
    IO.printerr(str(ex_value))
    sys.exit(1)

if __name__ == '__main__':
    if getattr(sys, 'gettrace', lambda: None)() is None:
        sys.excepthook = handleFatalException
    main()
