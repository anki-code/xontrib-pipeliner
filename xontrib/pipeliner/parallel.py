import sys
import traceback
from multiprocessing import Pool, cpu_count
from xonsh.tools import print_color


def _print_error(message):
    try:
        print_color('{YELLOW}' + message + '{RESET}', file=sys.stderr)
    except Exception:
        print(message, file=sys.stderr)


class PipelinerParallel(object):
   def __init__(self, code, show_errors=True, skip_empty_output_lines=False):
       self.code = code
       self.show_errors = show_errors
       self.skip_empty_output_lines = skip_empty_output_lines

   def _eval_line(self, args):
       """Evaluate one line; return (result, changed, is_error)."""
       ctx = {}
       try:
           # Mac issue - https://github.com/anki-code/xontrib-pipeliner/issues/4#issuecomment-812814445
           ctx = __xonsh__.ctx
       except:
           pass
       ctx['line'] = args[0]
       ctx['num'] = args[1]
       try:
           result = eval(self.code, ctx)
       except Exception as e:
           if self.show_errors:
               _print_error(
                   f'Error line {args[1] + 1}: {args[0]!r}: {type(e).__name__}: {e}'
               )
           return None, False, True
       changed = result is not None and str(result) != args[0]
       return result, changed, False

   def f(self, args):
       result, _changed, _is_error = self._eval_line(args)
       return result

   def go(self, func_args, stdout):
       stats = {
           'input_lines': len(func_args),
           'output_lines': 0,
           'changed_lines': 0,
           'skipped_lines': 0,
           'errors': 0,
       }
       with Pool(cpu_count()) as p:
           parallel_tasks = p.imap_unordered(self, func_args)
           for result, changed, is_error in parallel_tasks:
               if is_error:
                   stats['errors'] += 1
               if result is None or (
                   self.skip_empty_output_lines
                   and isinstance(result, str)
                   and not result.strip()
               ):
                   stats['skipped_lines'] += 1
                   continue
               stats['output_lines'] += 1
               if changed:
                   stats['changed_lines'] += 1
               print(result, file=stdout, flush=True)
       return stats

   def __call__(self, x):
     return self._eval_line(x)

if __name__ == '__main__':
    import sys
    ppl = PipelinerParallel("'this is parallel ' + line")
    lines = []
    for num in range(0,10):
        lines.append([f'test line {num}', num])
    ppl.go(lines, sys.stdout)
