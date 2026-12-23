import math, socket
from datetime import datetime, timedelta

LICENSE_SERVER_HOST = 'dopensource.com'
STORE_URL = 'https://dopensource.com/product-category/dsiprouter/'
SUPPORT_EMAIL = 'support@goflyball.com'
DOCS_URL = 'https://dsiprouter.readthedocs.io/en/latest/user/licenses.html'

# what a license unlocks and what happens without it, by license tag
FEATURES = {
    'DSIP_CORE': {
        'name': 'dSIPRouter Core Subscription',
        'effect': (
            'Software that connects to this server through the dSIPRouter API stops working, because API tokens are no '
            'longer accepted. Email alerts about call limits and failing endpoints stop as well. In the GUI, call detail '
            'records (CDRs) and upgrades are not available and no more than 2 voice agents can be created. '
            'Phone calls are not affected.'
        ),
        'restored': 'The API, the alerts and the pages in the GUI work again, there is nothing else to do.',
    },
    'DSIP_MSTEAMS': {
        'name': 'Microsoft Teams Direct Routing',
        'effect': (
            'Microsoft Teams users can no longer make or receive phone calls through this server. New calls to and from '
            'Teams are rejected, calls that are already connected are not cut off. Your Teams domains are kept, but they '
            'can not be added, changed or tested in the GUI.'
        ),
        'restored': 'Calls to and from Microsoft Teams work again, there is nothing else to do.',
    },
    'DSIP_STIRSHAKEN': {
        'name': 'STIR/SHAKEN',
        'effect': (
            'Outgoing calls are still sent, but they are no longer signed with STIR/SHAKEN. The people you call may see '
            '"Spam" or no verification mark, and some carriers block calls that are not signed. The caller ID of incoming '
            'calls is no longer checked.'
        ),
        'restored': 'Turn STIR/SHAKEN on again under System Settings -> STIR/SHAKEN if it was turned off, then reload Kamailio.',
    },
    'DSIP_TRANSNEXUS': {
        'name': 'TransNexus',
        'effect': (
            'Calls are still sent, but they no longer go through TransNexus. Outgoing calls are not signed or checked for '
            'fraud by TransNexus, so they may be marked as spam or blocked by some carriers. Incoming calls are no longer '
            'verified by TransNexus.'
        ),
        'restored': 'Turn the services on again under System Settings -> TransNexus if they were turned off, then reload Kamailio.',
    },
}

# why a license is not valid and what to do about it
# the text is followed by the list of the licenses
PROBLEMS = {
    'unverified': (
        'This server could not confirm that these licenses are valid, because it got no usable answer from the license server:',
        (
            'Make sure this server can reach https://{host} (outgoing TCP port 443). Check your firewall, proxy and DNS. '
            'To test it, run this on the server: curl -I https://{host}',
            'Then open System Settings -> License Manager and click Refresh.',
        )
    ),
    'machine': (
        'These licenses were activated on another machine. This happens when a license is moved to another server, or when a '
        'server or VM is copied, restored from a backup on a new VM, or moved to new hardware:',
        (
            'If this server replaces the old one: open System Settings -> License Manager on this server, add the same license '
            'key again and select "Move from another server". The license stops working on the old server.',
            'If both servers stay in use, each of them needs its own license. Buy one at {store} and add the key on this server.',
            'If another server replaced this one, remove the license on this server.',
        )
    ),
    'expired': (
        'These licenses expired:',
        (
            'Renew the license at {store}',
            'Then open System Settings -> License Manager and click Refresh. If you got a new license key, add it there instead.',
        )
    ),
    'inactive': (
        'These licenses are no longer active on the license server:',
        (
            'Open System Settings -> License Manager and add the license key again to activate it.',
            'If that fails, check the status of your license or subscription at https://{host}',
        )
    ),
    'hardware': (
        'This server could not determine its hardware ID, which is needed to check these licenses:',
        (
            'Restart dSIPRouter with this command: dsiprouter restart -dsiprouter',
            'Then open System Settings -> License Manager and click Refresh.',
        )
    ),
    'clock': (
        'The clock of this server is wrong, it is behind the time of the last license check. These licenses can not be '
        'checked:',
        (
            'Set the clock and turn on time synchronization: timedatectl set-ntp true',
            'Then open System Settings -> License Manager and click Refresh.',
        )
    ),
    'missing': (
        'There is no license for these features on this server.',
        ('Buy a license at {store} and add the key under System Settings -> License Manager.', )
    ),
    'expiring': (
        'These licenses will expire soon:',
        (
            'Renew the license at {store} before that date.',
            'Then open System Settings -> License Manager and click Refresh. If you got a new license key, add it there instead.',
        )
    ),
}


def formatDays(remaining):
    days = math.ceil(remaining / timedelta(days=1))
    return 'in 1 day' if days <= 1 else 'in {} days'.format(days)

def formatTime(value):
    return 'never' if value in (None, datetime.max) else value.strftime('%Y-%m-%d %H:%M')

def buildNotice(problem, tags, records, enforced_at=None, enforced=False):
    """
    Describe a problem with a license, what it means for the services and what to do about it

    :param problem:         key in PROBLEMS
    :type problem:          str
    :param tags:            license tags of the affected features
    :type tags:             Iterable[str]
    :param records:         last known state of the licenses with the problem or None if it is not known, by license id
    :type records:          dict
    :param enforced_at:     when the features stop working
    :type enforced_at:      datetime|None
    :param enforced:        whether the features stopped working
    :type enforced:         bool
    :return:                text of the notice
    :rtype:                 str
    """

    reason, steps = PROBLEMS[problem]
    features = [FEATURES[tag] for tag in sorted(tags) if tag in FEATURES]

    lines = ['Server: {}'.format(socket.gethostname()), '', 'What is wrong', reason]
    for license_id, record in records.items():
        lines.append('- License #{}'.format(license_id) if record is None else (
            '- License #{} ({}), expires: {}, last confirmed: {}'.format(
                license_id, ', '.join(record['tags']), formatTime(record['expires']), formatTime(record['verified'])
            )
        ))
    lines.append('')
    if len(features) > 0:
        if enforced:
            lines.append('What this means for you: these features have been turned off')
        else:
            lines.append('What this means for you: these features will be turned off on {} if this is not fixed'.format(
                formatTime(enforced_at)
            ))
        lines.extend('- {}: {}'.format(feature['name'], feature['effect']) for feature in features)
        lines.append('')
    lines.append('How to fix it')
    lines.extend('{}. {}'.format(i, step.format(host=LICENSE_SERVER_HOST, store=STORE_URL)) for i, step in enumerate(steps, 1))
    if enforced:
        lines.extend(('', 'After the license is valid again (the configuration of the features was kept)'))
        lines.extend('- {}: {}'.format(feature['name'], feature['restored']) for feature in features)
    lines.extend(('', 'More information: {}'.format(DOCS_URL), 'Need help? Contact {}'.format(SUPPORT_EMAIL)))
    return '\n'.join(lines)

def buildRestoredNotice(tags):
    """
    Describe the features that have a valid license again

    :param tags:    license tags of the features
    :type tags:     Iterable[str]
    :return:        text of the notice
    :rtype:         str
    """

    return '\n'.join((
        'Server: {}'.format(socket.gethostname()), '',
        'The license for these features was confirmed again, the previous warnings no longer apply:',
        *('- {}: {}'.format(FEATURES[tag]['name'], FEATURES[tag]['restored']) for tag in sorted(tags)),
    ))
