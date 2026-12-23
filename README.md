# dSIPRouter Platform


<p align="center">
  <a href="https://dsiprouter.org"><img src="docs/dsiprouter_300px.png" alt="dSIPRouter Logo" width="300"/></a>
</p>


## What is dSIPRouter?

dSIPRouter allows you to quickly turn [Kamailio](https://www.kamailio.org/) into an easy to use SIP Service Provider platform, which enables five basic use cases:

- **SIP Trunking services:**
Provide services to customers that have an on-premise PBX such as FreePBX, FusionPBX, Avaya, etc.
We have support for IP and credential based authentication.

- **Hosted PBX services:**
Proxy SIP endpoint requests to a multi-tenant PBX such as FusionPBX or a single-tenant PBX such as FreePBX.
We have an integration with FusionPBX that makes this really easy and scalable!

- **Microsoft Teams Direct Routing (Subscription Required):**
Interconnect your existing voice infrastructure or VoIP carrier with your Microsoft Teams environment, with dSIPRouter as the SBC.

- **WebRTC Proxy (Subscription Required):**
Register WebRTC clients to a PBX that only exposes its extensions over UDP and TCP.

- **Voice AI Gateway:**
Host and manage your Voice AI agents, and all the components needed to deploy them, from one interface.
We currently support OpenAI Realtime Agents and will add other Voice AI solutions based on demand.

The platform is managed from the dSIPRouter UI. It can be integrated into your existing workflow with our [API](https://www.postman.com/dopensource/workspace/dsiprouter/overview).

**Follow us at [#dsiprouter](https://twitter.com/dsiprouter) on X to get the latest updates on dSIPRouter**

### Project Web Site

Check out our official website [dsiprouter.org](https://dsiprouter.org)

### Demo System

Try out our demo system [demo.dsiprouter.net](https://demo.dsiprouter.net:5000/)

Demo system GUI Credentials:
- username: `admin`
- password: `ZmIwMTdmY2I5NjE4`

Demo system API Credentials:

You can test the API using the demo system. We have defined a [Postman](https://www.postman.com/dopensource/workspace/dsiprouter/overview) collection that makes the process easier. The API token is below:

- bearer token: `9lyrny3HOtwgjR6JIMwRaMej9LijIS835zhVbD8ywHDzXT07Xm6vem1sgfvWkFz3`

### Documentation

- Online: [dSIPRouter Documentation](https://dsiprouter.readthedocs.io/en/latest)
- In-app: every install serves the documentation of its own version at `https://<your dSIPRouter host>:5000/docs/index.html`.
It also has the developer documentation and a reference of all GUI and API routes.
- Changes: see the [release notes](https://github.com/dOpensource/dsiprouter/releases) and the [Changelog](CHANGELOG.md)

### Contributing

See the [Contributing Guidelines](CONTRIBUTING.md) for more details.
A current list of contributors can be found [here](CONTRIBUTORS.md)

### Getting Started

The [installation guide](https://dsiprouter.readthedocs.io/en/latest/installing.html) lists the supported operating systems and the prerequisites. The steps to install are:

- [Debian Based Systems](https://dsiprouter.readthedocs.io/en/latest/debian_install.html)
- [RHEL Based Systems](https://dsiprouter.readthedocs.io/en/latest/rhel_install.html)

To upgrade an existing install see the [upgrade guide](https://dsiprouter.readthedocs.io/en/latest/upgrading.html).

### Support

- Free Support: [dSIPRouter Slack Channel](https://join.slack.com/t/dsiproutercommunity/shared_invite/zt-1dtqvpyck-H9k~DYgJJ2XIFgh_rWqdPA)
- Paid Support: [dSIPRouter Support](https://dsiprouter.org/pricing/)

### Training

Details on training can be found [here](https://dopensource.com/product/dsiprouter-admin-course/)

### License

- Apache License 2.0, [read more here](LICENSE)

### Supported Features

#### Included

- Carrier Management
  - Manage carriers as a group
- Endpoint Management
  - Manage endpoints as a group
  - Call limiting per Endpoint Group
  - Call Detail Record reports per Endpoint Group
- Notification System
  - Over call limit notifications
  - Endpoint failure notifications
  - Call Detail Record notifications
- Enhanced DID Management
  - DID failover to a Carrier/Endpoint Group or DID
  - DID hard forwarding to a Carrier/Endpoint Group or DID
  - Flowroute DID synchronization
  - Number enrichment
- Enhanced Route Management
  - FusionPBX domain routing enhancements
  - Outbound / inbound DID prefix routing
  - Least cost locality outbound routing
  - Load balancing / sequential routing via groups
  - Integration with your own custom Kamailio routes
  - E911 priority routing
  - Local extension routing
  - Voicemail routing
- Security
  - Multiple users with role based access
  - TLS enabled by default, with certificate management in the UI
  - Rate-limiting / DOS protection
  - Teleblock blacklist support
- Administration
  - Backup and restore
  - Upgrades from the CLI
- WebSockets enabled by default
- Voice AI Gateway, up to 2 agents

#### Subscription Required

The [dSIPRouter subscriptions](https://dsiprouter.org/pricing/) add:

- Access to the API with an API token
- Call Detail Records in the UI
- Upgrades from the UI
- Voice AI Gateway without a limit on the number of agents
- WebRTC Proxy
- Microsoft Teams Direct Routing
- TransNexus integration
- STIR/SHAKEN
- High Availability
  - MySQL Active-Active replication
  - Pacemaker / Corosync Active-Passive floating IP
  - dSIPRouter cluster synchronization
  - Kamailio DMQ replication
