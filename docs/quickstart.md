# Local quickstart

This guide uses disposable demo data, not production credentials or data.
Docker with Compose, GNU Make, and free loopback ports 5432, 8000, and 5173 are
required. Building images requires access to the configured package registries.
See [development](../development.md) for host-side Python and Node tooling.

1. If there is no `.env` already, copy the example and replace the local JWT
   secret. Do not overwrite an existing environment file.

   ```sh
   cp .env.example .env
   ```

2. From the repository root, start the stack:

   ```sh
   make up
   ```

   Compose applies metadata migrations and seeds DuckDB **only if the
   warehouse file does not exist**. The first seed contains 1,000,000 orders
   and 480,000 monthly cohort records; wait for startup to finish.

3. In another terminal, check the API and open the UI:

   ```sh
   curl -fsS http://localhost:8000/healthz
   ```

   Visit [http://localhost:5173](http://localhost:5173), choose **Acme · regional
   analyst**, and select **Continue securely**. Local tokens expire after
   15 minutes; sign in again if required.

4. Select a region in **Revenue by region**, open **Explorer**, and inspect the
   glossary. The analyst's data is limited to the authorized organization
   units. Use **Sign out** before switching to another persona.

5. Open **Governance**. In **Metric drafts**, create and preview a draft; in
   **Health & adoption**, inspect the observed measures. Some measures will be
   unknown until sufficient events or inventory exist. A real GitHub release
   and real spreadsheet refresh need the external setup described in
   [how-to](how-to.md) and [operations](operations.md).

6. To stop the local stack while retaining its PostgreSQL and DuckDB volumes:

   ```sh
   make down
   ```

`make seed` replaces configured warehouse tables; run it only against a
deliberately disposable warehouse. `make sim-slow` and `make sim-normal`
recreate the local backend and can interrupt requests and jobs. Do not use
them against a shared stack without coordinating first.
