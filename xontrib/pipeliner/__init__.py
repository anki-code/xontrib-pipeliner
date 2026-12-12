"""Let your pipe lines flow thru the Python code in xonsh. """

import os
import sys
import traceback
import ast
from xontrib.pipeliner.parallel import PipelinerParallel
from xonsh.tools import print_color
from xontrib_pipeliner_asttokens import asttokens

def _preset_drop(line, num, args):
    """Drop empty lines."""
    if args:
        return None if line == args[0] else line
    else:
        return line if line.strip() else None

def _preset_fromlist(line, num, args):
    """Read python list representation and return the element by index."""
    lst = eval(line)
    if lst:
        if args:
            n = int(args[0])
            return lst[n] if n >= 0 and n < len(lst) else ""
        return str(lst[0])
    else:
        return ""

_default_presets = {
    "drop": _preset_drop,
    "len": "len(line)",
    "strip": "line.strip()",
    "lstrip": "line.lstrip()",
    "rstrip": "line.rstrip()",
    "split": lambda line, num, args: line.split(args[0] if args else None),
    "fromlist": _preset_fromlist,
    "lower": "line.lower()",
    "upper": "line.upper()",
    "title": "line.title()",
    "startswith": lambda line, num, args: line.startswith(args[0]),
    "endswith": lambda line, num, args: line.endswith(args[0]),
}

#
# Options for pl/ppl (see README "Options" section).
#
# Options must precede the expression/preset so preset arguments keep
# working unchanged (e.g. `pl split ,`). Every option can also be set
# by default through an environment variable; a command-line flag
# overrides the environment. Boolean options accept a `--no-` prefix
# and an optional `=true/false` (or 1/0, yes/no, on/off) value.
#
# Defaults preserve the historical behaviour: stop at the first error
# but show a concise error message (no traceback), pass empty lines
# through the expression, and print no statistics.
#

_default_options = {
    'skip_exceptions': False,
    'skip_empty_input_lines': False,
    'skip_empty_output_lines': False,
    'show_errors': True,
    'statistics': False,
}

_option_aliases = {
    '--skip-exceptions': 'skip_exceptions',
    '--skip-empty-input': 'skip_empty_input_lines',
    '--skip-empty-input-lines': 'skip_empty_input_lines',
    '--skip-empty-lines-input': 'skip_empty_input_lines',
    '--skip-empty-output': 'skip_empty_output_lines',
    '--skip-empty-output-lines': 'skip_empty_output_lines',
    '--skip-empty-lines-output': 'skip_empty_output_lines',
    '--show-errors': 'show_errors',
    '--show-errors-without-exceptions': 'show_errors',
    '--statistics': 'statistics',
    '--stats': 'statistics',
    '--show-statistics': 'statistics',
}

_option_env_vars = {
    'skip_exceptions': ('XONTRIB_PIPELINER_SKIP_EXCEPTIONS',),
    'skip_empty_input_lines': (
        'XONTRIB_PIPELINER_SKIP_EMPTY_INPUT_LINES',
        'XONTRIB_PIPELINER_SKIP_EMPTY_INPUT',
    ),
    'skip_empty_output_lines': (
        'XONTRIB_PIPELINER_SKIP_EMPTY_OUTPUT_LINES',
        'XONTRIB_PIPELINER_SKIP_EMPTY_OUTPUT',
    ),
    'show_errors': ('XONTRIB_PIPELINER_SHOW_ERRORS',),
    'statistics': (
        'XONTRIB_PIPELINER_STATISTICS',
        'XONTRIB_PIPELINER_SHOW_STATISTICS',
    ),
}

_options_help = (
    'Options (must precede the Python code/preset):\n'
    '  --skip-exceptions            Skip lines raising an exception and continue\n'
    '  --skip-empty-input-lines     Skip empty input lines (alias: --skip-empty-input)\n'
    '  --skip-empty-output-lines    Skip empty output lines (alias: --skip-empty-output)\n'
    '  --show-errors                Show concise errors without tracebacks (default)\n'
    '  --no-show-errors             Hide errors\n'
    '  --statistics                 Print line statistics to stderr (alias: --stats)\n'
    '  --help                       Show this help\n'
    'Boolean options also accept a --no- prefix and =true/false values, and\n'
    'every option can be set via the matching XONTRIB_PIPELINER_* env var.'
)

_true_values = {'1', 'true', 'yes', 'on'}
_false_values = {'0', 'false', 'no', 'off', ''}


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in _true_values:
        return True
    if text in _false_values:
        return False
    raise ValueError(f'Invalid boolean value: {value!r}')


def _xonsh_env():
    try:
        env = __xonsh__.env
    except Exception:
        return {}
    return env if hasattr(env, 'get') else {}


def _xonsh_ctx():
    try:
        return __xonsh__.ctx
    except Exception:
        return globals()


def _env_options(env):
    options = dict(_default_options)
    env = env or {}
    for key, names in _option_env_vars.items():
        for name in names:
            if name in env:
                options[key] = _as_bool(env[name])
                break
    return options


def _parse_options(args, env=None):
    """Split leading pl/ppl options from the remaining arguments.

    Returns ``(options, remaining_args)``. Raises ``ValueError`` for an
    unknown leading option or an invalid boolean value.
    """
    options = _env_options(env)
    options['help'] = False
    args = list(args or [])
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--':
            index += 1
            break
        if arg in ('-h', '--help'):
            options['help'] = True
            index += 1
            continue
        name, sep, value = arg.partition('=')
        negated = name.startswith('--no-')
        lookup = '--' + name[len('--no-'):] if negated else name
        if lookup not in _option_aliases:
            if isinstance(arg, str) and arg.startswith('-') and arg != '-':
                raise ValueError(f'Unknown option: {arg}')
            break
        if sep and negated:
            raise ValueError(f'Option {name} cannot combine negation with a value')
        key = _option_aliases[lookup]
        options[key] = _as_bool(value) if sep else not negated
        index += 1
    return options, args[index:]


def _print_error(message):
    try:
        print_color('{YELLOW}' + message + '{RESET}', file=sys.stderr)
    except Exception:
        print(message, file=sys.stderr)


def _new_stats():
    return {
        'input_lines': 0,
        'output_lines': 0,
        'changed_lines': 0,
        'skipped_lines': 0,
        'errors': 0,
    }


def _is_empty_output(res, options):
    return res is None or (
        options['skip_empty_output_lines']
        and isinstance(res, str)
        and not res.strip()
    )


def _print_statistics(stats):
    print(
        'Statistics:\n'
        f"input lines: {stats['input_lines']}\n"
        f"output lines: {stats['output_lines']}\n"
        f"changed lines: {stats['changed_lines']}\n"
        f"skipped lines: {stats['skipped_lines']}",
        file=sys.stderr,
    )


def _run_pl(fn, stdin, stdout, fn_args, options):
    """Process stdin lines through fn honouring options; return stats.

    Statistics: every input line is either written out or counted as
    skipped (empty input, empty/None output, exception, or not reached
    after a fatal exception), so skipped = input - output.
    """
    stats = _new_stats()

    if stdin is None:
        stats['input_lines'] = 1
        try:
            res = fn(None, 0, fn_args)
        except Exception as e:
            stats['errors'] += 1
            stats['skipped_lines'] += 1
            if options['show_errors']:
                _print_error(f'Error: {type(e).__name__}: {e}')
            return stats
        if _is_empty_output(res, options):
            stats['skipped_lines'] += 1
        else:
            stats['output_lines'] += 1
            stats['changed_lines'] += 1
            print(res)
        return stats

    lines = stdin.readlines()
    stats['input_lines'] = len(lines)
    for num, raw_line in enumerate(lines):
        line = raw_line.rstrip(os.linesep)
        if options['skip_empty_input_lines'] and not line.strip():
            stats['skipped_lines'] += 1
            continue
        try:
            res = fn(line, num, fn_args)
        except Exception as e:
            stats['errors'] += 1
            stats['skipped_lines'] += 1
            if options['show_errors']:
                _print_error(
                    f'Error line {num + 1}: {line!r}: {type(e).__name__}: {e}'
                )
            if not options['skip_exceptions']:
                # Lines not reached also count as skipped.
                stats['skipped_lines'] += len(lines) - num - 1
                break
            continue
        if _is_empty_output(res, options):
            stats['skipped_lines'] += 1
            continue
        stats['output_lines'] += 1
        if str(res) != line:
            stats['changed_lines'] += 1
        print(res, file=stdout, flush=True)
    return stats


def _pl_usage(presets):
    return (
        'Usage: <command> | <command> | ... | pl "<Python code or preset name>"\n'
        'Example: echo "123" | pl "line[::-1]"\n'
        'Example: echo " 123 " | pl strip\n'
        'Example: printf "1\\nx\\n2\\n" | pl --skip-exceptions --statistics "int(line)"\n'
        + _options_help + '\n'
        'Presets:\n' + '\n'.join(f"  {p}: {repr(v) if type(v) is str else (getattr(v, '__doc__', 'func') or 'func')}" for p, v in presets.items())
    )


def _pl(args, stdin, stdout):
    presets = {**_default_presets, **_xonsh_env().get('XONTRIB_PIPELINER_PRESETS', {})}
    try:
        options, args = _parse_options(args, _xonsh_env())
    except ValueError as e:
        print(f'Error: {e}', file=sys.stderr)
        print(_pl_usage(presets), file=sys.stderr)
        return

    if options['help'] or len(args) == 0:
        if not options['help']:
            print('Error: Python code not found', file=sys.stderr)
        print(_pl_usage(presets), file=sys.stderr)
        return

    if args[0] in presets:
        preset = presets[args[0]]
        if callable(preset):
            fn = preset
        elif isinstance(preset, str):
            fn = eval('lambda line, num, args:' + preset, _xonsh_ctx())
        else:
            print_color('{YELLOW}' + f'Unsupported type: {preset!r}' + '{RESET}', file=sys.stderr)
            return
    else:
        fn = eval('lambda line, num, args:' + args[0], _xonsh_ctx())

    stats = _run_pl(fn, stdin, stdout, args[1:], options)
    if options['statistics']:
        _print_statistics(stats)


def _ppl_usage():
    return (
        'Usage: <command> | <command> | ... | ppl "<Python code>"\n'
        'Example: echo "123" | ppl "line[::-1]"\n'
        'Example: printf "1\\nx\\n2\\n" | ppl --skip-exceptions --statistics "int(line)"\n'
        + _options_help
    )


def _ppl(args, stdin, stdout):
    try:
        options, args = _parse_options(args, _xonsh_env())
    except ValueError as e:
        print(f'Error: {e}', file=sys.stderr)
        print(_ppl_usage(), file=sys.stderr)
        return

    if options['help'] or len(args) == 0 or stdin is None:
        if not options['help']:
            if stdin is None:
                print('Error: Command output not found', file=sys.stderr)
            else:
                print('Error: Python code not found', file=sys.stderr)
        print(_ppl_usage(), file=sys.stderr)
        return

    batch_size = 1000
    stats = _new_stats()
    func_args = []

    def run_batch():
        if not func_args:
            return
        xppl = PipelinerParallel(
            args[0],
            show_errors=options['show_errors'],
            skip_empty_output_lines=options['skip_empty_output_lines'],
        )
        batch_stats = xppl.go(func_args, stdout)
        for key in ('output_lines', 'changed_lines', 'skipped_lines', 'errors'):
            stats[key] += batch_stats[key]
        func_args.clear()

    for num, raw_line in enumerate(stdin.readlines()):
        stats['input_lines'] += 1
        line = raw_line.rstrip(os.linesep)
        if options['skip_empty_input_lines'] and not line.strip():
            stats['skipped_lines'] += 1
            continue
        func_args.append([line, num])
        if len(func_args) >= batch_size:
            run_batch()

    run_batch()
    if options['statistics']:
        _print_statistics(stats)


try:
    aliases['pl'] = _pl
    aliases['ppl'] = _ppl
except NameError:
    # Imported outside a xonsh session (e.g. in tests): the alias
    # functions stay available through this module.
    pass
del _pl, _ppl


#
# Experimental
#

try:
    aliases['plx'] = lambda a, i, o: aliases['pl']([f'print(f"{a[0]}", file=sys.stderr) or execx(f"{a[0]}")'], i, o)
    aliases['pplx'] = lambda a, i, o: aliases['ppl']([f'print(f"{a[0]}", file=sys.stderr) or execx(f"{a[0]}")'], i, o)
except NameError:
    pass
