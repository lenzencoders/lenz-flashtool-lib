"""Tables of BiSS commands and flags, made from lenz_flashtool/biss/commands.py while building the documentation."""
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective

from lenz_flashtool.biss import commands

logger = logging.getLogger(__name__)

# Not for customers: they write permanent data or keys. The build warns about any other command that no table shows.
NOT_DOCUMENTED = {'loadseriald', 'loaddevid', 'loadkey'}


def table(header, rows, widths):
    """Returns the RST lines of a table."""
    lines = ['.. list-table::', '   :header-rows: 1', f'   :widths: {widths}', '']
    for row in [header, *rows]:
        lines += [f'   {"* -" if i == 0 else "  -"} {cell}' for i, cell in enumerate(row)]
    return '\n'.join(lines)


class BissCommands(SphinxDirective):
    """``.. biss-commands:: name name ...`` shows these commands."""
    required_arguments = 1
    final_argument_whitespace = True

    def run(self):
        names = self.arguments[0].split()
        unknown = [name for name in names if name not in commands.biss_commands]
        if unknown:
            raise self.error(f'not in biss_commands: {", ".join(unknown)}')
        self.env.biss_commands_shown = getattr(self.env, 'biss_commands_shown', set()) | set(names)
        rows = [(f'``{name}``', commands.biss_commands[name][1]) for name in names]
        return self.parse_text_to_nodes(table(('Command', 'What it does'), rows, '20 80'))


class BissStates(SphinxDirective):
    """``.. biss-states:: DICTIONARY Header`` shows a dictionary of numbers and names."""
    required_arguments = 2

    def run(self):
        rows = [(number, f'``{name}``') for number, name in getattr(commands, self.arguments[0]).items()]
        return self.parse_text_to_nodes(table((self.arguments[1], 'Name'), rows, '15 85'))


def check_all_shown(_app, env):
    """Warns if a new command is in the library but not in the documentation."""
    missing = set(commands.biss_commands) - getattr(env, 'biss_commands_shown', set()) - NOT_DOCUMENTED
    if missing:
        logger.warning('BiSS commands missing in the documentation: %s', ', '.join(sorted(missing)))


def setup(app):
    """Registers the directives."""
    app.add_directive('biss-commands', BissCommands)
    app.add_directive('biss-states', BissStates)
    app.connect('env-check-consistency', check_all_shown)
    return {'parallel_read_safe': False}
