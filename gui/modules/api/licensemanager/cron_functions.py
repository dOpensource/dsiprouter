import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import math, socket
from datetime import datetime, timedelta
from shared import IO
from sysloginit import initSyslogLogger
from modules.api.licensemanager.functions import (
    LICENSED_SETTINGS, disableLicensedSettings, getEnabledLicensedSettings, loadLicenseNotices, sendLicenseNotice,
    sendResetNotice, syncLoadableLicensesToGlobalState, updateLicenseNotices, updatePendingResets
)


# days before a license expires that a warning is sent, in ascending order
WARNING_DAYS = (1, 7, 14, 30)
# time between the notice and the reset for a license that expired without a warning or is invalid for another reason
GRACE_PERIOD = timedelta(days=7)

def warnBeforeExpiration(lc, notice, now):
    """
    Send the warning that is due for a license, warnings of skipped runs are combined into one
    A warning that could not be sent is tried again on the next run

    :param lc:      license to check
    :type lc:       WoocommerceLicense
    :param notice:  notices sent for the license, updated in place
    :type notice:   dict
    :param now:     time of the check
    :type now:      datetime
    :return:        None
    :rtype:         None
    """

    remaining = lc.expires - now
    due = next((days for days in WARNING_DAYS if remaining <= timedelta(days=days)), None)
    if due is None or remaining <= timedelta(0):
        return
    if notice['warned_days'] is not None and notice['warned_days'] <= due:
        return

    message = 'The dSIPRouter license {} ({}) on {} expires in {} day(s), on {}.'.format(
        lc.id, ', '.join(lc.tags), socket.gethostname(), math.ceil(remaining / timedelta(days=1)), lc.expires
    )
    enabled = getEnabledLicensedSettings(lc.tags)
    if len(enabled) > 0:
        message += ' If it is not renewed and no other valid license covers them, these settings will be disabled: {}.'.format(
            ', '.join(sorted(enabled))
        )
    if sendLicenseNotice('dSIPRouter license is about to expire', message):
        notice['warned_days'] = due


def invalidReason(lc, now):
    """
    Describe why a license is not valid

    :param lc:      license that is not valid
    :type lc:       WoocommerceLicense
    :param now:     time of the check
    :type now:      datetime
    :return:        reason, to be used after the name of the license
    :rtype:         str
    """

    if lc.expires <= now:
        return 'expired on {}'.format(lc.expires)
    if not lc.machine_match:
        return 'is associated with another machine'
    return 'is not active'


def checkLicenses(licenses, failed):
    """
    Warn about licenses that are about to expire and disable the settings that have no valid license

    :param licenses:    licenses of this node that were loaded, with the current data from the license server
    :type licenses:     list[WoocommerceLicense]
    :param failed:      licenses that failed to load by id: name of the error, last known tags or None
    :type failed:       dict
    :return:            None
    :rtype:             None
    """

    now = datetime.now()
    saved = loadLicenseNotices()

    for message in saved['unsent_notices']:
        sendResetNotice(message)

    # the notices of a license that failed to load are kept
    notices = {license_id: notice for license_id, notice in saved['licenses'].items() if license_id in failed}
    for lc in licenses:
        notice = saved['licenses'].get(str(lc.id))
        # a renewed license starts over
        if notice is None or notice['expires'] != lc.expires:
            notice = {'expires': lc.expires, 'warned_days': None, 'grace_start': None, 'grace_notified': False}
        if lc.valid:
            notice.update(grace_start=None, grace_notified=False)
        notices[str(lc.id)] = notice

    def saveNotices():
        with updateLicenseNotices() as state:
            state['licenses'] = notices

    for lc in licenses:
        warnBeforeExpiration(lc, notices[str(lc.id)], now)
        # saved after each license, notices are not repeated if a later one is interrupted
        saveNotices()

    updates, finished_tags = {}, []
    # the settings that lost their license, by the license that expires last
    invalid = {}
    for tag in LICENSED_SETTINGS:
        enabled = getEnabledLicensedSettings([tag])
        names = ', '.join(sorted(enabled))
        matches = [lc for lc in licenses if tag in lc.tags]
        if len(enabled) == 0 or any(lc.valid for lc in matches):
            finished_tags.append(tag)
        elif any(tags is None or tag in tags for _, tags in failed.values()):
            IO.logwarn('a license that may have the tag {} was not loaded, settings left enabled: {}'.format(tag, names))
        elif tag in saved['pending_resets']:
            finished_tags.append(tag)
            updates.update(enabled)
        elif len(matches) == 0:
            IO.logwarn('no license with the tag {}, settings left enabled: {}'.format(tag, names))
        else:
            last = max(matches, key=lambda lc: lc.expires)
            invalid.setdefault(str(last.id), (last, {}))[1].update(enabled)

    for license_id, (lc, enabled) in invalid.items():
        notice = notices[license_id]
        # only a license that expired after a warning is reset without another notice
        if lc.expires > now or notice['warned_days'] is None:
            if notice['grace_start'] is None:
                notice['grace_start'] = now
            grace_end = notice['grace_start'] + GRACE_PERIOD
            if now < grace_end:
                if not notice['grace_notified']:
                    notice['grace_notified'] = sendLicenseNotice(
                        'dSIPRouter license is not valid',
                        'The dSIPRouter license {} ({}) on {} {}. '
                        'If there is no valid license by {} these settings will be disabled: {}.'.format(
                            lc.id, ', '.join(lc.tags), socket.gethostname(), invalidReason(lc, now),
                            grace_end.replace(microsecond=0), ', '.join(sorted(enabled))
                        )
                    )
                saveNotices()
                continue
        updates.update(enabled)

    if len(updates) > 0 and not disableLicensedSettings(updates):
        return
    if not set(finished_tags).isdisjoint(saved['pending_resets']):
        updatePendingResets(remove=finished_tags)


def syncLicenses():
    """
    Refresh the licenses of the running GUI from the license server and check them
    Nothing is checked if no license could be loaded

    :return:    whether all licenses were checked
    :rtype:     bool
    """

    licenses, failed, error = [], {}, None
    try:
        licenses, failed = syncLoadableLicensesToGlobalState()
    except Exception as ex:
        error = ex

    # not called from the GUI, so logging is not setup yet
    # it is setup after the requests to the license server, they are logged with the license key in the URL
    initSyslogLogger()

    if error is not None:
        IO.logerr('could not sync the licenses ({}), they were not checked'.format(type(error).__name__))
        return False
    for license_id, (error_name, _) in failed.items():
        IO.logerr('could not load the license {} ({})'.format(license_id, error_name))
    if len(licenses) == 0 and len(failed) > 0:
        IO.logerr('could not load any license, they were not checked')
        return False

    checkLicenses(licenses, failed)
    return len(failed) == 0
