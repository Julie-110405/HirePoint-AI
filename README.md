HirePoint AI is an AI-powered recruitment and applicant screening system built using Python Flask, PostgreSQL, HTML, CSS, JavaScript, and Google Gemini API.

1. Prerequisites

Install the following software before running the project:

- Visual Studio Code
- Python 3.12
- Git
- Node.js and npm
- Railway CLI
- Live Server extension for VS Code

To install Railway CLI, open a terminal and run:

```powershell
npm install -g @railway/cli
```




2. Clone the Repository

1. Open the HirePoint-AI repository on GitHub.
2. Click the green **Code** button.
3. Copy the HTTPS repository URL.
4. Open Visual Studio Code.
5. Press `Ctrl + Shift + P`.
6. Search for and select `Git: Clone`.
7. Paste the repository URL.
8. Select a folder where the project will be saved.
9. Open the cloned project in VS Code.

Make sure the opened project folder contains the `backend`, `database`, and `frontend` folders.




3. Install Python Dependencies

Open a terminal in VS Code by selecting **Terminal > New Terminal**.

Run:

```powershell
python -m pip install -r backend/requirements.txt
```

Wait until the installation is complete.





4. Configure Environment Variables

Run:

```powershell
Copy-Item backend/.env.example backend/.env
```

Open the `.env` file inside the `backend` folder.

Request the required environment variable values from the project owner through a secure channel.

For local development, the database connection must use:

- Host: `127.0.0.1`
- Port: `15432`
- Database: `railway`
- Username: `postgres`

Use the database password provided by the project owner. Configure the remaining environment variables, including the Gemini API key and secret key, according to `.env.example`.

**Important:** Never upload or commit the `.env` file to GitHub.




5. Set Up Railway Access (One-Time Setup)

All members will use the existing shared Railway PostgreSQL database named `hirepoint-db`.

Ask the project owner to grant access to the Railway project.

Authenticate Railway CLI:

```powershell
railway login
```

Complete the authentication process in your browser.

If you do not have an existing SSH key, generate one:

```powershell
ssh-keygen -t ed25519
```

Accept the default file location. Do not overwrite an existing SSH key.

Register your public SSH key with Railway:

```powershell
railway ssh keys add --key "$HOME\.ssh\id_ed25519.pub" --name "HirePoint-Laptop"
```

If authentication or SSH registration fails, contact the project owner before proceeding.





6. Run HirePoint AI

Two terminals must remain running during local development.

### Terminal 1 — Connect to the Railway Database

Run:

```powershell
railway connect hirepoint-db --project 57a3f3b7-f246-493f-b8ef-38cdc86ee36d --environment production --tunnel-only --port 15432
```

Wait for:

```text
PostgreSQL tunnel open
```

Do not close this terminal.

### Terminal 2 — Start the Flask Backend

Click the `+` button in the VS Code terminal panel to open another terminal.

Run:

```powershell
python backend/app.py
```

Wait for:

```text
Running on http://127.0.0.1:5000
```

Do not close this terminal.

### Open the Frontend

1. Open the `frontend` folder in VS Code.
2. Locate the main HTML page.
3. Right-click the HTML file.
4. Select **Open with Live Server**.
5. The website should open automatically in your browser.

You can now test the website's registration, login, and other features.

## 7. Daily Startup Commands

After completing the initial setup, only the following commands are required whenever running the project locally.

**Terminal 1:**

```powershell
railway connect hirepoint-db --project 57a3f3b7-f246-493f-b8ef-38cdc86ee36d --environment production --tunnel-only --port 15432
```

**Terminal 2:**

```powershell
python backend/app.py
```

Open the frontend using Live Server.

If Railway authentication has expired, authenticate again before connecting.




8. Troubleshooting

| Problem | Solution |
|---|---|
| Cannot reach the server | Check if the Flask backend is running. |
| Database connection failed | Check if the Railway tunnel is running. |
| Module not found | Install the Python dependencies again. |
| Unauthorized Railway access | Check Railway authentication and project permissions. |
| Missing environment variables | Check the `backend/.env` file. |




9. Important Reminders

- All members use the same Railway database.
- Database changes may affect other group members.
- Do not delete or reset shared database tables.
- Do not commit passwords, API keys, or `.env` files.
- Use dummy applicant information during testing.
- Keep both terminals running while using the website.
- Press `Ctrl + C` in each terminal when finished.




10. Deployment

- Frontend: Vercel
- Backend: Railway
- Database: Railway PostgreSQL
- Version Control: GitHub
- AI Integration: Google Gemini API

Once the frontend and backend are fully deployed and configured, users can access the website without running local terminals.
