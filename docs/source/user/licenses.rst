.. _licenses:

Licenses
^^^^^^^^

Licenses are added and removed under System Settings -> License Manager or with ``dsiprouter licensemanager``.
A license belongs to a single node, in a cluster the settings below are configured on each node.

Expiration Warnings
-------------------

The licenses are checked once a day. A warning is sent 30, 14, 7 and 1 day(s) before a license expires.
After a renewal the warnings start over, licenses without an expiration date are ignored.

To receive the warnings by email:

1) Click on System Settings -> Global Settings.

2) Set ``DSIP_LICENSE_EMAIL`` to the address, separate multiple addresses with a comma, and click Save.

3) Make sure the email server is configured, see the ``MAIL_`` settings on the same page.

When ``DSIP_LICENSE_EMAIL`` is empty the warnings are only written to the system log.

Disabled Settings
-----------------

The settings below are turned off when no valid license with the tag is left:

===================     ========================================================================
License Tag             Settings
===================     ========================================================================
DSIP_TRANSNEXUS         ``TRANSNEXUS_AUTHSERVICE_ENABLED``, ``TRANSNEXUS_VERIFYSERVICE_ENABLED``
DSIP_STIRSHAKEN         ``STIR_SHAKEN_ENABLED``
===================     ========================================================================

- When a license is removed the settings are turned off right away.
  If another license could not be checked at that moment, the next daily check turns them off.
- When a license expires the settings are turned off by the next daily check.
- When a license expires without a warning, is not active anymore or can not be verified, a notice is sent first and the
  settings are turned off 7 days later.
- When there was no valid license on this machine before, the settings are turned off by the next daily check.

A notice lists the settings that were turned off, the email is sent again with the next daily check if it fails.
The settings are turned off in the running Kamailio as well. If that fails the UI shows that a reload is required.
The configuration of the features (hosts, prefixes, certificates) is kept, enable them again after adding or renewing a license.

When Kamailio is reloaded, settings are only sent if they have a valid license or during the 7 days after a notice, even if they
are turned on in ``settings.py``. They are sent as soon as the license is verified again.

License Server
--------------

The node must be able to reach ``https://dopensource.com`` to check the licenses.

- A license stays valid for 7 days after the license server confirmed it the last time.
- After that a notice is sent, and the settings are turned off 7 days later if the license server still can not be reached.
- If the settings were turned off, turn them on again when the license server can be reached.

The last known state of the licenses is stored in ``/etc/dsiprouter/gui/license_state.json`` and belongs to a single machine.
Without this file there is no notice and no period of 7 days until a license was verified again.
When a node is moved or cloned, activate a license on the new machine.
