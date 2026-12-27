# GPTActionHub: A Repository of GPT actions

API hosts and GPT creators meet to create capable GPTs.

Live at [gptactionhub.com](https://gptactionhub.com)

## For API Hosts

* API setup: Adhere to a standard API specification for seamless action integration.
* API directory
* Logs of usage

## For GPT Creators

* Action Integration: Enhance GPT models by incorporating selected marketplace actions.
* Combine actions across providers
* Stats and logs

## Local development

Use Python 3.11.18 to match CI and the service images. Run these commands from the repository root.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install wheel==0.46.3 setuptools==84.2.1
python -m pip install -r portal/requirements.txt -r proxy/requirements.txt pytest==9.0.3
python -m pip check
SERVICE=portal python -m pytest -q tests
SERVICE=proxy python -m pytest -q tests
```

The tests use local fixtures and need no running database, accounts or API keys.

### Start the portal and proxy

1. Start a disposable CouchDB instance bound to loopback on port 5984. Set
   `ADMIN_USER` and `ADMIN_PASSWORD` in your shell for this local instance.
   Run `python init-db.py` once to create the two databases and a development
   user. The script uses fixed development credentials. Keep this instance
   isolated and unset both admin variables afterwards.
2. Generate two independent values for a **new** development database.

   ```sh
   export FLASK_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
   export ENCRYPTION_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
   ```

   Keep these values in a private local secret store outside the repository and
   load the same values on subsequent runs. The portal requires a private
   `FLASK_SECRET` for signed sessions. Replacing it signs users out. The
   `ENCRYPTION_KEY` must remain available to read previously saved action keys.
   To use GitHub login, also set `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`
   from your own development OAuth app.
3. Start the portal in that shell.

   ```sh
   (cd portal && python -m flask --app main run --host 127.0.0.1 --port 10002)
   ```

4. From the repository root in another terminal, start the proxy.

   ```sh
   . .venv/bin/activate
   (cd proxy && python -m uvicorn proxy:app --host 127.0.0.1 --port 10004)
   ```

Use the action's generated username and password for HTTP Basic authentication
when calling the proxy. Configure any credentials for the upstream API separately
on the action. The proxy removes the incoming Authorization header before forwarding.

### Fixie.ai tools

For each generated tool, set `GPTACTIONHUB_ACTION_CREDENTIAL` on the Node.js
server to the action's `username:password` value from the Authentication panel.
The tool encodes the value when it starts. Keep it out of source files and
browser bundles. When upgrading, regenerate existing tools and configure the
server environment before switching to the new exports.
