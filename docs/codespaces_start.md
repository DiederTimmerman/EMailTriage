#Python envrironment

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
 -- or --
python -m pip install -r requirements.txt
## NVM
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/master/install.sh | bash

## Squad
npm install --global --allow-scripts=@bradygaster/squad-cli,koffi,protobufjs @bradygaster/squad-cli
squad init

## make folder strcutre
- Add Main en tools.py
- Add start_backend.ps file

## execute backend
brosse /docs
curl "http://127.0.0.1:8000/health"

- Customer
curl -G "http://127.0.0.1:8000/customers/lookup" \
  --data-urlencode "email=michael.turner@northwindexample.com"

- Invoice 
curl -G "http://127.0.0.1:8000/invoices/INV-2026-1847" \
  --data-urlencode "customer_id=CUST-77821"

- Wrong invoice
curl -i -G "http://127.0.0.1:8000/invoices/INV-2026-1847" \
  --data-urlencode "customer_id=CUST-55390"

# Make env example and env file for foundry

# Make docs

- Make Squad start
- Make version oen foleder and aat single_agent_v1.md prompt