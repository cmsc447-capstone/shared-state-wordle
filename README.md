This is the initial complete version of the CMSC 447 Capstone Project Back-end.

Authored by: M.Leon

# Shared-State Wordle

This project is a multiplayer implementation of the _New York Times_ Wordle. This back-end API was developed by Miguel Leon, Kamalakar Reddy, Abrha Kesetebrhan, and Jacob Emde.

There are a few notable features of the back-end included in this release. 

Most importantly the back-end enables for players to play together across the internet in two main ways. Players are able to join a matchmaking pool where the server pairs them, or alternatively, allows for players to directly invite their friends to play by sharing a game invite.

In order to play players are **required** to register an account with a unique username and email. Sensitive information is safely stored and hashed by Supabase. Upon login, each player is given a JWT. This enables players to stay logged into their account.

Like standard wordle, there is a total of **six** guesses allowed in total per game, in other words each players is allowed to make **three** guesses each. The winner is determined by which every player lands the solution.

During the progression of each games the server stores a detailed recording of each games including, who played, what each player guesses _and in which order_, when the game started and ended, how the game concluded, and who won each game. These details are presistently recorded in a PostgreSQL instance and can be retrieved at any time by the player. This feature allows for players to view all the games they played and other interesting game statistics.

## Middleware integrations

Team B's module in `evalutaor/` handles guess checking and guess validation. Neither require additional install steps. Please avoid running `evaluator` since running it would create a second Virtual Environment inside `evaluator/`.

## How to run this project

In order to run this project on your local machine there are a number of required software:

- Python 3.15.2
- Git
- Docker
- Supabase CLI 2.X

Once you have all the required software you can copy the `main` branch of the project repository and move into the root directory using the following commands:

```bash
git clone https://github.com/cmsc447-capstone/shared-state-wordle.git
cd shared-state-wordle
```

Next, you will need to create and enter an isolated Python virtual environment. This can be achieved using the following commands:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Next, you can start the local database. To do this run the following commands and wait for it to complete. Please note that this command may take a while to complete.

```bash
supabase start
```

Importantly, you will have to create your own .env file, since we omit this from appearing on the publically shared repository. To do this you can run the following command that will format and create the file for you:

```bash
cat > .env <<EOF
SUPABASE_URL=$(supabase status -o env | grep '^API_URL' | cut -d= -f2- | tr -d '"')
SUPABASE_SECRET_KEY=$(supabase status -o env | grep '^SECRET_KEY' | cut -d= -f2- | tr -d '"')
SUPABASE_PUBLISHABLE_KEY=$(supabase status -o env | grep '^PUBLISHABLE_KEY' | cut -d= -f2- | tr -d '"')
FLASK_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
CORS_ORIGINS=https://shared-multiplayer-wordle.netlify.app
EOF
```

`CORS_ORIGINS` is a comma-separated list of the frontend sites. This way browsers are able to call the API. If you run the frontend locally be sure to add its URL. Other tools like `curl` and the included test are not affect by CORS.

Now, you will need to populate the database with valid "wordle" words. We provided text file containing words for both English and Spansh (limited). Run the following command to import the word lists into you database:

```bash
python seed_words.py
```

Next, you will have to pick between a localhost server or a production-style server (Like the one we deployed at https://shared-state-wordle.onrender.com). 


For development:

```bash
flask --app flask_server run --port 5000
```

Production-esque:


```bash
gunicorn -w 4 -b 0.0.0.0:5000 flask_server:app
```

In any case the API can be reached at http://127.0.0.1:5000. (See docs/API.md for routes)

Finally, you can run the programs complete tests by using the following commands:

```bash
pip install pytest
```
```bash
pytest -v
```

**To stop the database** run `supabase stop`.

## Other helpful resources:

docs/API.md for complete route documentation.
