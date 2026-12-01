# Shared State-Wordle API

## Authentication

Every route except `POST /users/login` needs an access token in the `Authorization` header

```
Authorization: Bearer <access_token>
```

**Getting the token**: the `access_token` is returned from `POST /users/login`. This is a Supabase session token.

**Sending the token**: Clients never send in `player_id` since the token's user ID is the same as the `player_id`.

**Guests**: Not implemented.

**Expiry**: Login response includes `expires_at` as UNIX seconds. After the indicated date requests will return 401 and a new token is required.

#### **Errors**
| CODE | JSON          | MEANING |
| ---- | ------------- | ---- |
| 401  | `{"error": "Unauthorized"}` | Headers are missing, or the token is invalid/expired |
| 403  | `{"error": "Forbidden"}` | A token was used somewhere where it is not authorized (No implemented anywhere, yet) |


## Game State

### GET /games/\<uuid:game_id\>

**Retrieve game state**. The game state can be retrieved at any point only by the games participants. The answer is only returned when the game is finished. `ended_at`, `players`, `guesses`, and `current_turn` changes through game progression. The following example is for a completed matchmaking game.

**Note**
- `status` can be:
    - `waiting` to indicate that an invite game is waiting for the second player to join
    - `started` to indicate that a game (invite|match) is in progress
    - `finished` to indicate that a game (invite|match) is completed
- `ended_at` is null untill the game is finished
- `language` can be `eng`(English) or `esp`(Spanish)
- `game_type` can be:
    - `match` a matchmaking game
    - `invite` an invite game
- `players` will include a single player if the second player hasn't joined yet or, can include two players once both players are seated
- `answer` only appears once a game is complete regardless of how it was complete.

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
| 404  | `{"error": "Not Found"}` | game_id is invalid UUID |

---
---

## Matchmaking

### POST /games/match

**Join matchmaking.** A player is only allowed to join matchmaking if they are not already in an active game. If the route is called twice, a 202 is returned and the player *will* keep their place in line. 


Status code 201. Player was match immediately.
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

---

### GET /games/match

By: Miguel

**Check status of matchmaking**. When players aren't instantly matched they should continuously poll this route. Which will response with either of the following. 

#### **Responses**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 200  | `{"queued": true, "game_id": null}` | Player is still waiting in queue. |
| 200  | `{"queued": false, "game_id": "<game_id>"}` | Player was matched. |
| 200  | `{"queued": false, "game_id": null}` | Player is no longer in queue. |

---

### DELETE /games/match

By: Miguel

**Exit matchmaking**. A player leaves matchmaking and is dequeued. A player is automatically removed from matchmaking if, they are matched with another player in the matchmaking pool, or create, or accept a game invite.

Status code is *always* 204. This makes it safe to call when when not in matchmaking.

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
| 409  | `{"error": "You are already in a game"}` | Player tried to create invite while in an active game. |

---

### DELETE /games/\<uuid:game_id\>

**Cancel invite**. Only the host is allowed to cancel an invite. An invite can only be cancelled if the game is not active. Outgoing invites are automatically cancelled when a player joins matchmaking or attempts to accept a _**different**_ invite.

Successful status code is 204.

#### **Errors**
| CODE | JSON  | MEANING |
| ---- | ----- | ------- |
| 403  | `{"error": "Only the host can canel this game"}` | Player attempted to cancel a game they were not the host for. |
| 404  | `{"error": "Game not fonud"}` | Player attempted to cancel a game that did not exist. |
| 404  | `{"error": "Not Found"}` | game_id is invalid UUID |
| 409  | `{"error": "Unable to cancel an active game"}` | Player attempted to cancel a game that was in progress. |
| 409  | `{"error": "Unable to cancel an active game"}` | Player attempted to cancel a game but the guest joined during the transaction. |

---

### POST /games/\<uuid:game_id\>/join

An invite can only be accepted if the recipient is not currently in an active game. A player is only allowed to accept an invite that they did not create.  

**Status Code: 200**. The second player succesfully joined the as player two in the invite game.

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
| 404  | `{"error": "Not Found"}` | game_id is invalid UUID |
| 409  | `{"error": "This game is already in progress"}` | Player attempted to join an active game. |
| 409  | `{"error": "You are already in this game"}` | Player attempted to join their own game. |
| 409  | `{"error": "This game is full"}` | Player attempted to join accept the invite but another player joined before their transaction was complete. |
| 409  | `{"error": "You are already in a game"}` | Player attempted to join while in an active game. |

---
---

## User login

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

Status code 200. Successful login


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
| 401  | `{"error": "Invalid username or password"}` | If the username or password is incorrect. |

---
---