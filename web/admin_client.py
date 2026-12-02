"""Client of the small, root-owned local administration service."""
import json
import socket


def admin_call(operation, **fields):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(3700 if operation == 'update' else 45)
        connection.connect('/run/printserver-admin/control.sock')
        connection.sendall(json.dumps({'operation': operation, **fields}).encode() + b'\n')
        response = connection.makefile('rb').readline(65537)
    if len(response) > 65536:
        raise RuntimeError('Слишком большой ответ службы управления')
    result = json.loads(response)
    if not result.get('ok'):
        raise RuntimeError(result.get('error', 'Ошибка службы управления'))
    return result.get('result', {})
