# Shared State-Wordle API

## Authentication

Every route except `POST /users/login` and `POST /users` needs an access token in the `Authorization` header.

```
Authorization: Bearer <access_token>
```

**Getting the token**: the `access_token` is returned from `POST /users/login`. This is a Supabase session token.

**Sending the token**: Clients never send in `player_id` since the token's user ID is the same as the `player_id`.

**Guests**: Not implemented.

**Expiry**: The login response includes `expires_at` as UNIX seconds. After the indicated date, requests will return 401 and a new token is required.

#### **Errors**
| CODE | JSON          | MEANING |
| ---- | ------------- | ---- |
| 401  | `{"error": "Unauthorized"}` | Headers are missing, or the token is invalid/expired |
| 403  | `{"error": "Forbidden"}` | A token was used somewhere where it is not authorized (not implemented anywhere yet) |


## Game State

### GET /games/\<uuid:game_id\>

**Retrieve game state**. The game state can be retrieved at any point only by the game's participants. The answer is only returned when the game is finished. `status`, `ended_at`, `players`, `guesses`, `current_turn`, and each player's `result` change through game progression. The following example is for a completed matchmaking game.

**Note**
- `status` can be:
    - `waiting` to indicate that an invite game is waiting for the second player to join
    - `started` to indicate that a game (invite|match) is in progress
    - `finished` to indicate that a game (invite|match) is completed
- `ended_at` is null until the game is finished
- `language` can be `eng` (English) or `esp` (Spanish)
- `game_type` can be:
    - `match` a matchmaking game
    - `invite` an invite game
- `players` will include a single player if the second player hasn't joined yet, or can include two players once both players are seated
- `result` is null until the game is finished, then it can be:
    - `win` the player made the correct guess
    - `loss` the other player made the correct guess
    - `draw` all 6 guesses were used without a correct guess
- `current_turn` is the `player_id` of the player who guesses next. It is null unless `status` is `started`
- `feedback` has one character per letter of the guess. `GGGGG` means the guess was correct. Currently only `G` (right letter, right spot) and `B` (anything else) are used; the final format will come from Team B's module
- `answer` only appears once a game is complete, regardless of how it was completed.

Status code 200.

```json
{
    "game_id": "<uuid>",
    "status": "finished",
    "created_at": "<timestamp>",
    "ended_at": "<timestamp>",
    "language": "<language>",
    "game_type": "match",
    "players": [
        {"player_id": "<uuid>",
         "username": "<name>",
         "turn_order": 1,
         "result": "win"
        },
        {"player_id": "<uuid>",
         "username": "<name>",
         "turn_order": 2,
         "result": "loss"
        }
    ],
    "guesses": [
        {"attempt_num": 1,
         "player_id": "<uuid>",
         "word": "<guess>",
         "feedback": "GGGGG",
         "made_at": "<timestamp>"
        }
    ],
    "current_turn": null,
    "answer": "<answer>"
}
```

#### **Errors**
| CODE | JSON          | MEANING |
| ---- | ------------- | ---- |
| 403  | `{"error": "You did not play in this game"}` | If an unauthorized user is attempting to get the game state. |
| 404  | `{"error": "Game not found"}` | Game was not found. |
| 404  | `{"error": "Not Found"}` | game_id is an invalid UUID. |

---
---

## Matchmaking

### POST /games/match

**Join matchmaking**. A player is only allowed to join matchmaking if they are not already in an active game. If the route is called twice, a 202 is returned and the player *will* keep their place in line. 


Status code 201. Player was matched immediately.
```json
{
    "queued": false,
    "game_id": "<game_id>"
}
```
---

Status code 202. Enqueued, no match was available.
```json
{
    "queued": true,
    "game_id": null
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 404  | `{"error": "No player found for this account"}` | Player account not found. |
| 409  | `{"error": "You are already in a game"}` | Player tried to queue while in an active game. |
| 409  | `{"error": "Unable to cancel an active game"}` | Player's pending invite was being cancelled automatically, but a guest joined it during the transaction. |

---

### GET /games/match

**Check status of matchmaking**. When players aren't instantly matched, they should continuously poll this route, which will respond with any of the following. 

#### **Responses**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 200  | `{"queued": true, "game_id": null}` | Player is still waiting in queue. |
| 200  | `{"queued": false, "game_id": "<game_id>"}` | Player was matched. |
| 200  | `{"queued": false, "game_id": null}` | Player is no longer in queue. |

---

### DELETE /games/match

**Exit matchmaking**. A player leaves matchmaking and is dequeued. A player is automatically removed from matchmaking if they are matched with another player in the matchmaking pool, or create or accept a game invite.

Status code is *always* 204. This makes it safe to call when not in matchmaking.

---
---

## Invites

### POST /games

**Create invite**. A player is allowed to create a game invite only if they are not already in an active game. 

Status code 201. Game was created.

```json
{
    "game_id": "<game_id>",
    "status": "waiting",
    "language": "<language>"
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 404  | `{"error": "No player found for this account"}` | Player account not found. |
| 409  | `{"error": "You are already in a game"}` | Player tried to create an invite while in an active game, or while they already have a pending invite. |

---

### DELETE /games/\<uuid:game_id\>

**Cancel invite**. Only the host is allowed to cancel an invite. An invite can only be cancelled if the game is not active. Outgoing invites are automatically cancelled when a player joins matchmaking or attempts to accept a _**different**_ invite.

Successful status code is 204.

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 403  | `{"error": "Only the host can cancel this game"}` | Player attempted to cancel a game they were not the host for. |
| 404  | `{"error": "Game not found"}` | Player attempted to cancel a game that did not exist. |
| 404  | `{"error": "Not Found"}` | game_id is an invalid UUID. |
| 409  | `{"error": "Unable to cancel an active game"}` | Player attempted to cancel a game that was in progress or already finished. |
| 409  | `{"error": "Unable to cancel an active game"}` | Player attempted to cancel a game, but the guest joined during the transaction. |

---

### POST /games/\<uuid:game_id\>/join

An invite can only be accepted if the recipient is not currently in an active game. A player is only allowed to accept an invite that they did not create.  

Status code 200. The second player successfully joined as player two in the invite game.

```json
{
    "game_id": "<game_id>",
    "status": "started",
    "turn_order": 2
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 404  | `{"error": "Game not found"}` | Player attempted to join a game that does not exist. |
| 404  | `{"error": "Not Found"}` | game_id is an invalid UUID. |
| 409  | `{"error": "This game is already in progress"}` | Player attempted to join an active or finished game. |
| 409  | `{"error": "You are already in this game"}` | Player attempted to join their own game. |
| 409  | `{"error": "This game is full"}` | Player attempted to accept the invite, but another player joined before their transaction was complete. |
| 409  | `{"error": "You are already in a game"}` | Player attempted to join while in an active game. |
| 409  | `{"error": "Unable to cancel an active game"}` | Player's own pending invite was being cancelled automatically, but a guest joined it during the transaction. |

---
---

## Gameplay

### POST /games/\<uuid:game_id\>/guess

**Submit a guess.** Only a player in the game can submit a guess, and only on their turn while the game is in progress. The guess must be exactly 5 letters and must exist in the word list for the game's language. The game ends when a guess is correct or the last guess is used.

**Capitalization:** English guesses are not case sensitive (`apple`, `APPLE`, and `Apple` are the same guess). Spanish guesses are case sensitive, because accented letters are written as capitals: `á é í ó ú ü ñ` are written `A E I O U N`. For example, `acuNe` is a valid guess and `acune` is not. Do not lowercase Spanish guesses before sending them.

**Request body example:**

```json
{
    "guess": "<word>"
}
```

Status code 201. The guess was recorded.

```json
{
    "game_id": "<game_id>",
    "guess": "<guess>",
    "feedback": "GBBBG",
    "attempt_num": 1,
    "game_over": false
}
```

#### **Errors**

| CODE | JSON | MEANING |
| ---- | ---- | ------- |
| 400 | `{"error": "Guess is required"}` | The body is missing, is not a JSON object, or `guess` is missing, blank, or not a string. |
| 400 | `{"error": "Guess must be a 5-letter word"}` | The guess is not exactly 5 letters (numbers, symbols, and spaces are rejected). |
| 400 | `{"error": "Not a valid word"}` | The word is not in the word list for the game's language. |
| 403 | `{"error": "You did not play in this game"}` | The user is not a player in the game. |
| 404 | `{"error": "Game not found"}` | The game was not found. |
| 409 | `{"error": "This game is not in progress"}` | The game has not started or has already finished. |
| 409 | `{"error": "This game is already over"}` | The game was already won or all guesses were used. |
| 409 | `{"error": "It is not your turn"}` | The other player is next to guess. |
| 409 | `{"error": "A guess was just submitted, try again"}` | Another guess took this turn first (for example, a double-click). |
| 409 | `{"error": "Your guess could not be recorded"}` | The guess was valid but could not be saved. |

---
---

## User routes

### POST /users

**Creates a *new* user**. This route is public and does not need an `Authorization` header. If the username, email, and password are valid and not already taken, a Supabase Auth user and its player row are created. The account is created with the email already confirmed, so no confirmation email is sent. **No tokens are returned**; call `POST /users/login` afterwards to get a session.

**Request body example**.

```json
{
    "username": "<username>",
    "email": "<email>",
    "password": "<password>",
    "lang_code": "esp"
}
```

**Fields**
- `username` (required) is 3 to 20 characters long and uses only letters, numbers, and underscores. Leading and trailing whitespace is trimmed. Usernames are unique regardless of capitalization, so `Sam` and `sam` conflict.
- `email` (required) must look like `name@domain.tld`. It is trimmed and converted to lowercase before it is stored.
- `password` (required) must be at least 8 characters. It is not trimmed.
- `lang_code` (optional) is the player's preferred language, either `eng` or `esp`. Defaults to `eng` if omitted.

Status code 201. Account was created.

```json
{
    "player_id": "<uuid>",
    "username": "<username>"
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 400  | `{"error": "Missing account details"}` | The body is missing, is not valid JSON, or is not a JSON object. |
| 400  | `{"error": "Username, email and password are required"}` | One of the three fields is missing or is not a string. |
| 400  | `{"error": "Invalid username (characters or formatting not allowed)"}` | The username is not 3 to 20 characters of letters, numbers, or underscores. |
| 400  | `{"error": "Invalid email (characters or formatting not allowed)"}` | The email is not formatted like a valid address. |
| 400  | `{"error": "Password is too weak"}` | The password is shorter than 8 characters, or was rejected by Supabase Auth. |
| 400  | `{"error": "Unknown language code"}` | `lang_code` is not a string, or is not a supported language (`eng` or `esp`). |
| 409  | `{"error": "Username already taken"}` | Another account already uses this username (case-insensitive). |
| 409  | `{"error": "Email already registered"}` | Another account already uses this email. |

Validation is checked in order: username, email, password. Only the first problem is reported.

---

### POST /users/login

**Logs in an *existing* user**. If the credentials are valid, the server returns the user's information and Supabase authentication tokens.

The `access_token` is used to authenticate subsequent API requests through the `Authorization: Bearer <access_token>` header. The `refresh_token` is used to obtain a new access token when the current one expires. `expires_at` indicates when the access token expires. The `user_id` identifies the authenticated user. The `username` identifies the user within the application.

**Request body example**.

```json
{
    "username": "<username>",
    "password": "<password>"
}
```

Status code 200. Successful login.


```json
{
    "user_id": "<user_id>",
    "username": "<username>",
    "access_token": "<access_token>",
    "refresh_token": "<refresh_token>",
    "expires_at": 1796083200
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 400  | `{"error": "Bad Request"}` | The body is not valid JSON. |
| 401  | `{"error": "Invalid username or password"}` | If the username or password is incorrect. |
| 415  | `{"error": "Unsupported Media Type"}` | The request was not sent with `Content-Type: application/json`. |

---

### POST /users/refresh

**Refreshes** a users `access_token`, `refresh_token`, and `expires_at` attributes. 

Status code 200. The refresh token was accepted and new tokens were issued.

```json
{
    "access_token": <access_token>,
    "refresh_token": <refresh_token>,
    "expires_at": 1796083200
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 400  | `{"error", "Missing refresh token"}` | JSON could not be understood or no refresh token was attached.
| 401  | `{"error", "Invalid refresh token"}` | The refresh token submitted was invalid.

---

### POST /users/edit/language

**Change language preference**. Sets the player's preferred language. Matchmaking only pairs players who have the same language, and invite games use the host's language.

**Request body example**.

```json
{
    "lang_code": "esp"
}
```

Status code 200. Language was updated.

```json
{
    "lang_code": "esp"
}
```

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 400  | `{"error": "Missing language code"}` | The body is not a JSON object, or `lang_code` is missing or not a string. |
| 400  | `{"error": "Invalid language code"}` | `lang_code` is not a supported language (`eng` or `esp`). |
| 400  | `{"error": "Bad Request"}` | The body is not valid JSON. |
| 404  | `{"error": "No player found for this account"}` | Player account not found. |
| 415  | `{"error": "Unsupported Media Type"}` | The request was not sent with `Content-Type: application/json`. |

---

### POST /users/history

**Get the user's game history**. Returns every game the user has played in, including games still in progress, newest first (by `created_at`). No request body is needed: the user comes from the access token.

Returns every game that the user has played in, including games that are still active sorted by the newest first. Additionally the response includes details about the game results:
- `winner` is the `player_id` of the winner and is null for a draw or an active game
- `result` is this user's personal result (`win`, `loss` or `draw`) and is null for active games. 

_always_ Status code 200. A user who has not played any games gets `"games": []`.

This route always returns Status Code 200:

```json
{
    "player_id": "<your_uuid>",
    "games": [
        {
            "game_id": "<uuid>",
            "status": "finished",
            "created_at": "<timestamp>",
            "ended_at": "<timestamp>",
            "language": "<language>",
            "game_type": "match",
            "players": [
                {"player_id": "<your_uuid>", "username": "<name>", "turn_order": 1, "result": "win"},
                {"player_id": "<opponent_uuid>", "username": "<name>", "turn_order": 2, "result": "loss"}
            ],
            "guesses": [
                {"attempt_num": 1, "player_id": "<your_uuid>", "word": "<guess>", "feedback": "GGGGG", "made_at": "<timestamp>"}
            ],
            "current_turn": null,
            "answer": "<answer>",
            "winner": "<your_uuid>",
            "result": "win"
        }
    ]
}
```

---
---
