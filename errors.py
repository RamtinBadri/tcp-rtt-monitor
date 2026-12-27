"""Protocol error codes and human-readable explanations.

Only the code is transmitted: ERROR <error_code>\n. Descriptions are for
terminal output, so they do not change the message format.
"""

ERROR_DESCRIPTIONS = {
    'INVALID_UTF8': 'Message is not valid UTF-8.',
    'ALREADY_INITIALIZED': 'HELLO was already accepted for this connection.',
    'INVALID_HELLO': 'HELLO requires one nonempty client ID without whitespace.',
    'HELLO_REQUIRED': 'Send a valid HELLO before PING or STATS.',
    'INVALID_PING': 'PING requires positive integer sequence and attempt numbers.',
    'SESSION_COMPLETE': 'Statistics have already been saved for this session.',
    'SERVER_BUSY': 'The connection has reached its limit of pending response workers.',
    'INVALID_STATS': 'STATS must contain valid JSON with matching identities and consistent statistics.',
    'SAVE_FAILED': 'The server could not save statistics to the CSV file.',
    'INVALID_COMMAND': 'The command is unknown or missing.',
    'LINE_TOO_LONG': 'The message exceeds the server limit of 65536 bytes.',
}


def describe_error(message):
    """Return a terminal-friendly message without modifying the wire protocol."""
    parts = message.split()
    if len(parts) == 2 and parts[0] == 'ERROR':
        description = ERROR_DESCRIPTIONS.get(parts[1])
        if description:
            return f'{message} | {description}'
    return message
