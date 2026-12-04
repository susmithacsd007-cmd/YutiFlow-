YuktiFlow

## Run the current web application

Run these commands from the repository root:

~~~powershell
cd frontend
npm ci
npm run dev
~~~

The default mode uses synthetic sample data. For a live connection, use the frontend environment settings in `frontend/.env.example` and start the relevant backend. The PostgreSQL setup is documented in [backend_pg/README.md](backend_pg/README.md). The SQLite backend setup is in [STAGE05.md](STAGE05.md). The order-intake integration is documented in [frontend/ORDER_INTAKE.md](frontend/ORDER_INTAKE.md).
