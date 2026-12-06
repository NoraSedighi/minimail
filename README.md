# MiniMail - Part 1

This implementation covers the first project section only:
- TCP server on port 2525
- 4-byte big-endian length-prefixed UTF-8 JSON messages
- REGISTER, LOGIN, QUIT
- SEND, LIST, FETCH, DELETE
- SQLite persistence
- PBKDF2 password hashing with a per-user random salt
- Concurrent clients using one thread per connection
- Basic logging and tests

It intentionally does not implement DNS, HELLO/RELAY between domains, or attachments.

## Requirements

Python 3.10+; no third-party packages are required.

Run commands from the project root.

## Start the server

Windows PowerShell:

```powershell
$env:MAIL_HOST="127.0.0.1"
$env:MAIL_PORT="2525"
$env:MAIL_DOMAIN="a.test"
python -m mailserver.main
```

## Start a client

Open another terminal in the project root:

```powershell
$env:MAIL_HOST="127.0.0.1"
$env:MAIL_PORT="2525"
$env:MAIL_DOMAIN="a.test"
python -m client.commands
```

## Run tests

```powershell
python -m unittest discover -s tests -v
```

## Runtime files

The server creates `data/minimail.sqlite3` and `logs/mailserver.log`.
These files are runtime data and must not be committed to Git.

## Important protocol behavior

- Every request is followed by exactly one response.
- A client must wait for the response before sending its next request.
- Before login, only REGISTER, LOGIN, and QUIT are supported.
- After login, SEND, LIST, FETCH, DELETE, and QUIT are supported.
- QUIT responds with code 200 and then closes the connection.
- This section supports text-only emails within the configured domain.
- A duplicate `msg_id` with identical content is accepted without creating a second email.
- A duplicate `msg_id` with different content returns code 409, even if the original email was deleted.
