# Contribution Guide

This guide will provide you with the tools to start developing on the dSIPRouter platform and contributing back to the community.

## Getting Started

First we will get our dev environment setup.
We recommend you create a local or cloud hosted VM for your dev environment.

1. Fork the repo on GitHub, clone your fork and create a feature branch from the **qa** branch of dSIPRouter.
All changes are merged to **qa** first, **master** only has released versions.
The release tags are needed to update the changelog, forks do not get new ones on their own.
In this example we want to add support for **Ubuntu 24.04**.

    ```bash
    git clone https://github.com/<your username>/dsiprouter.git /opt/dsiprouter
    cd /opt/dsiprouter
    git remote add upstream https://github.com/dOpensource/dsiprouter.git
    git fetch --tags upstream
    git checkout --no-track -b feature-ubuntu-24.04 upstream/qa
    ```

2. Install dSIPRouter with dev options.
You may need different flags depending on where you deploy (servernat, etc..)

    ```bash
    ./dsiprouter.sh install -all -servernat -with_dev
    ```

    This will run through the entire install process, then configure your git environment for the dsiprouter repo.
    For the rest of this walkthrough assume your starting location is in project root (default `/opt/dsiprouter`).

3. Make your changes..
Then prior to commit make sure you reset any defaults in `settings.py` or `kamailio.cfg`.
You should **not** be committing the generated versions from `/etc/dsiprouter`, this will include changes to the defaults.
Instead you should check which changes you need to keep by running diff:

    ```bash
    diff /etc/dsiprouter/gui/settings.py /opt/dsiprouter/gui/settings.py
    ```

    You should be able to pick out which changes were generated on install and which changes you need to keep.
    You can then merge the changes you need into the project source files.

4. Then commit, and push the changes to the feature branch of your fork.

    ```bash
    git add <changed files>
    git commit
    git push -u origin feature-ubuntu-24.04
    ```

   This will run the git hooks setup earlier and automatically do the following:
   - update python dependencies in requirements.txt
   - update the changelog doc
   - update the contributors doc
   - resolve git references in your commit message

   If you are committing to a different remote (i.e. not origin), then you need to let our hooks know beforehand.
   This is useful if you have write access to dSIPRouter, or you have another downstream remote:

   ```bash
   git commit --remote=upstream
   git push upstream
   ```

5. Create a Pull Request against the **qa** branch of `dOpensource/dsiprouter`.
Describe what was changed, why, and how it was tested, and link the issue it resolves.
See the [Github Docs](https://help.github.com/en/github/collaborating-with-issues-and-pull-requests/creating-a-pull-request) for more information.

## Testing

- `testing/` has shell tests that run on an installed system, run all of them with `make -C testing all` or one with `make -C testing run UNIT=1.sh`.
See the [test documentation](testing/README.md) for what each of them covers.
- `testing/e2e/` has browser tests of the UI. Set `DSIP_BASE_URL`, `DSIP_TEST_ADMIN_USER` and `DSIP_TEST_ADMIN_PASS` to run them against your dev system:

    ```bash
    pnpm install
    pnpm run install:browsers
    pnpm test
    ```

## Core Architecture Principles

- Installation should be less than 10 minutes
- Someone with basic SIP knowledge should be able to configure it and place a test call within 10 minutes
- The API structure should follow the Web UI

### File Structure

### Modules

#### Structure

Our module architecture has been loosely defined for a while, but we now want to define the structure and start moving all modules into this structure.
Each module should have these components:

| Component | Location | Purpose |
| --------- | -------- | ------- |
| module.js | gui/static/js/ | Contains the UI Javascript for a module |
| module.css | gui/static/css/ | Contains the Cascading Style Sheets for a module |
| module.py | gui/modules/module | Contains the Python scripts |

For example, this is what the "***Domain***" module looks like:

| Component | Location | Purpose |
| --------- | -------- | ------- |
| domain.js | gui/static/js/ | Contains the UI Javascript for a module |
| domain.css | gui/static/css/ | Contains the Cascading Style Sheets for a module |
| domain*.py | gui/modules/domain/ | Contains the Python scripts |
| domain*.sql | gui/modules/domain/ | SQL Scripts for installing the database table structure for the module |

#### Packaging

Modules not installed during dSIPRouter install should be packaged in a zipfile with an install script.
The install script should place the components defined in the [Structure](#structure) section into their proper locations.

#### Auto-discovery

Modules should be automatically discoverable.
This means that a new module should become automatically available from the UI without restarting the UI

### API Structure

We are in the process of refactoring most of the application so that all of the GUI components leverages the API.  Currently, the core API reside in gui/modules/api.

#### Adding an API

The following steps will guide you through the process of adding a new API to
dSIPRouter.  We handle all of the security on your behalf.

1. Add a subdirectory in gui/modules/api/new_api
2. Copy sample_api.py to gui/modules/api/new_api/routes.py
3. Add the following line to the imports section of gui/dsiprouter.py

```
from modules.api.new_api.routes import new_api
```

4. Add the following line to gui/dsiprouter to register the new API

```
app.register_blueprint(new_api)
```

5. Restart dSIPRouter

6. Test the new API

```
export DSIP_TOKEN=<api token>
export DSIP_HOST=<ip or hostname of dSIPRouter>
curl --insecure -H "Authorization: Bearer $DSIP_TOKEN" -X GET https://$DSIP_HOST:5000/api/v1/new_api/new_entity
```


## Usability

### Web UI standards

The buttons on the page should follow the color scheme defined below:

| Button Name | Button Purpose | Button Background Color | Bootstrap5 class / Custom class |
|-------------|----------------|-------------------------|---------------------------------|
| Reload | Reload Core dSIPRouter Components | #2188B0 | btn-reload |
| Add | Add new configuration | #198754 | btn-success |
| Update | Update a configuration | | btn-warning |
| Delete | Delete a configuration | | btn-danger |

### Development Environment

### dsiprouter.sh

- Do not put platform specific commands in this file.  Use the component/OS distribution/version.sh file to place those commands.

For example, if we need to install the Letsencrypt OS package so that it can be used for Kamailio on debian, then you would
place it in the kamailio/debian/9.sh and kamailio/debian/10.sh file
