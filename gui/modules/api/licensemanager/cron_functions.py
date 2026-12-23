import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import math, socket
from datetime import timedelta
from shared import IO
from sysloginit import initSyslogLogger
from modules.api.licensemanager.functions import (
    LICENSED_SETTINGS, disableLicensedSettings, getEnabledLicensedSettings, getGraceEnd, getLicenseProblem, isTagLicensed,
    loadLicenseState, recordLicenses, sendLicenseNotice, sendResetNotice, sendWithheldSettings,
    syncLoadableLicensesToGlobalState, updateLicenseState, updatePendingResets
)


# days before a license expires that a warning is sent, in ascending order
WARNING_DAYS = (1, 7, 14, 30)

def warnBeforeExpiration(license_id, record, now):
    """
    Send the warning that is due for a license, warnings of skipped runs are combined into one
    A warning that could not be sent is tried again on the next run

    :param license_id:  id of the license
    :type license_id:   str
    :param record:      last known state of the license
    :type record:       dict
    :param now:         time of the check
    :type now:          datetime
    :return:            None
    :rtype:             None
    """

    remaining = record['expires'] - now
    due = next((days for days in WARNING_DAYS if remaining <= timedelta(days=days)), None)
    if due is None or remaining <= timedelta(0):
        return
    if record['warned_days'] is not None and record['warned_days'] <= due:
        return

    message = 'The dSIPRouter license {} ({}) on {} expires in {} day(s), on {}.'.format(
        license_id, ', '.join(record['tags']), socket.gethostname(), math.ceil(remaining / timedelta(days=1)), record['expires']
    )
    enabled = getEnabledLicensedSettings(record['tags'])
    if len(enabled) > 0:
        message += ' If it is not renewed and no other valid license covers them, these settings will be disabled: {}.'.format(
            ', '.join(sorted(enabled))
        )
    if sendLicenseNotice('dSIPRouter license is about to expire', message):
        # saved after each license, warnings are not repeated if a later one is interrupted
        with updateLicenseState() as state:
            if license_id in state['licenses']:
                state['licenses'][license_id]['warned_days'] = due


def checkLicenses(verified, failed, now):
    """
    Warn about licenses that are about to expire and disable the settings that have no valid license

    :param verified:    ids of the licenses that were loaded from the license server
    :type verified:     list[str]
    :param failed:      ids of the licenses that failed to load, their last known state is used
    :type failed:       list[str]
    :param now:         time of the check
    :type now:          datetime
    :return:            None
    :rtype:             None
    """

    state = loadLicenseState()
    for message in state['unsent_notices']:
        sendResetNotice(message)
    for license_id in verified:
        if license_id in state['licenses']:
            warnBeforeExpiration(license_id, state['licenses'][license_id], now)

    updates, finished_tags = {}, []
    # the tags in a grace period without a notice, by the license that expires last
    notices = {}
    state = loadLicenseState()
    records = state['licenses']
    for tag in LICENSED_SETTINGS:
        enabled = getEnabledLicensedSettings([tag])
        if len(enabled) == 0 or isTagLicensed(state, tag, now):
            finished_tags.append(tag)
            continue

        last = max((x for x in records if tag in records[x]['tags']), key=lambda x: records[x]['expires'], default=None)
        # it may have been renewed since the last response of the license server
        unknown = any(x not in records or tag in records[x]['tags'] for x in failed)
        # only a license that was removed or expired after a warning is reset without another notice
        expected = not unknown and (tag in state['pending_resets'] or (
            last is not None and records[last]['expires'] <= now and records[last]['warned_days'] is not None
        ))
        grace_end = None if expected else getGraceEnd(state, tag, now)
        if grace_end is None:
            finished_tags.append(tag)
            updates.update(enabled)
        elif not state['grace'][tag]['notified']:
            reason = 'There is no license for {} on {}.'.format(tag, socket.gethostname()) if last is None else \
                'The dSIPRouter license {} ({}) on {} {}.'.format(
                    last, ', '.join(records[last]['tags']), socket.gethostname(), getLicenseProblem(state, records[last], now)
                )
            notices.setdefault((reason, grace_end), []).append(tag)

    for (reason, grace_end), tags in notices.items():
        if sendLicenseNotice(
            'dSIPRouter license is not valid',
            '{} If there is no valid license by {} these settings will be disabled: {}.'.format(
                reason, grace_end.replace(microsecond=0), ', '.join(sorted(getEnabledLicensedSettings(tags)))
            )
        ):
            with updateLicenseState() as state:
                for tag in set(tags).intersection(state['grace']):
                    state['grace'][tag]['notified'] = True

    if len(updates) > 0 and not disableLicensedSettings(updates):
        return
    if not set(finished_tags).isdisjoint(loadLicenseState()['pending_resets']):
        updatePendingResets(remove=finished_tags)


def syncLicenses():
    """
    Refresh the licenses from the license server and check them
    The last known state is used for licenses that could not be loaded

    :return:    whether all licenses were loaded
    :rtype:     bool
    """

    licenses, failed, error = [], {}, None
    try:
        licenses, failed = syncLoadableLicensesToGlobalState()
    except Exception as ex:
        error = type(ex).__name__

    # not called from the GUI, so logging is not setup yet
    # it is setup after the requests to the license server, they are logged with the license key in the URL
    initSyslogLogger()

    if error is not None:
        IO.logerr('could not load the licenses ({}), using their last known state'.format(error))
        failed = {license_id: error for license_id in loadLicenseState()['licenses']}
    else:
        for license_id, error_name in failed.items():
            IO.logerr('could not load the license {} ({}), using its last known state'.format(license_id, error_name))

    verified = [str(lc.id) for lc in licenses]
    now = recordLicenses(licenses, prune=True)
    sendWithheldSettings(now)
    checkLicenses(verified, list(failed), now)
    return error is None and len(failed) == 0
