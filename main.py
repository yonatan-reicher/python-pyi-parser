from dataclasses import dataclass
from sys import argv


@dataclass(frozen=True, slots=True)
class Type:
    """ A type in a .pyi file. """
    text: str
    args: tuple['Type', ...] = ()

    @staticmethod
    def obj() -> 'Type':
        return Type(text='object')

    @staticmethod
    def none() -> 'Type':
        return Type(text='None')

    def __repr__(self) -> str:
        if self.args == ():
            return self.text
        else:
            args_str = ', '.join(str(arg) for arg in self.args)
            return f"{self.text}[{args_str}]"


@dataclass(frozen=True, slots=True)
class Class:
    """ A definition of a class in a .pyi file. """
    name: str
    inherits: tuple[Type, ...]
    members: list['Class | Func | Var']

    def __repr__(self) -> str:
        def indent(s: str) -> str:
            lines = s.splitlines()
            return '\n'.join(' ' * 4 + line for line in lines)

        inherits = '(' + ', '.join(map(str, self.inherits)) + ')' if self.inherits else ''
        ms = '\n'.join(repr(m) for m in self.members)
        return f"""
class {self.name}{inherits}:
{indent(ms)}
        """.strip()


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    typ: Type | None
    has_default: bool

    def __repr__(self) -> str:
        s = self.name
        if self.typ is not None:
            s += f": {self.typ}"
        if self.has_default:
            s += " = ..."
        return s


@dataclass(frozen=True, slots=True)
class Func:
    name: str
    params: tuple[Param, ...]
    returns: Type

    def __repr__(self) -> str:
        params_str = ', '.join(map(str, self.params))
        return f"def {self.name}({params_str}) -> {self.returns}: ..."


@dataclass(frozen=True, slots=True)
class Var:
    name: str
    typ: Type

    def __repr__(self) -> str:
        return f"{self.name}: {self.typ}"


@dataclass(frozen=True, slots=True)
class File:
    members: list[Class | Func | Var]

    def __repr__(self) -> str:
        return '\n\n'.join(map(str, self.members))


class _ParseState:
    def __init__(self, text: str):
        self.text = text
        self.lines = text.splitlines()
        self.row = 0  # 0-based
        self.column = 0  # 0-based

    def is_valid(self) -> bool:
        return 0 <= self.row < len(self.lines) and \
            0 <= self.column <= len(self.lines[self.row])

    def rest_of_line(self) -> str:
        assert self.is_valid()
        return self.lines[self.row][self.column:]

    def skip_line(self):
        self.row += 1
        self.column = 0

    def line_done(self):
        assert self.rest_of_line().strip() == '', f"""
Line should end here: {self.row + 1}:{self.column + 1}, instead
got '{self.rest_of_line()}'
        """.strip()
        self.row += 1
        self.column = 0

    def try_line_done(self) -> bool:
        if self.rest_of_line().strip() == '':
            self.line_done()
            return True
        return False

    def try_pop(self, s: str) -> bool:
        assert self.is_valid()
        if self.rest_of_line().startswith(s):
            self.column += len(s)
            return True
        return False

    def pop(self, s: str):
        assert self.try_pop(
            s), f"Expected '{s}' at {self.row + 1}:{self.column + 1}"

    def pop_char(self) -> str:
        assert self.is_valid()
        c = self.lines[self.row][self.column]
        self.column += 1
        return c

    def pop_indent(self):
        assert self.is_valid()
        indent = 0
        while True:
            if self.try_pop(' '):
                indent += 1
            elif self.try_pop('\t'):
                indent += 4  # Treat tab as 4 spaces
            else:
                return indent

    def skip_whitespace(self):
        whitespace = (' ', '\t')
        if any(self.try_pop(c) for c in whitespace):
            self.skip_whitespace()

    def read_until(self, *ends: str) -> tuple[str, str]:
        """
        Reads until one of the given strings is found. Returns the string read
        before the separator, and the separator.
        """
        assert self.is_valid()
        acc = ''
        end_is_sep = '\n' in ends
        while True:
            if not self.is_valid():
                raise ValueError('Unexpected end of input')
            for end in ends:
                if self.try_pop(end):
                    return acc, end
            if end_is_sep and self.column >= len(self.lines[self.row]):
                return acc, '\n'
            acc += self.pop_char()

    def read_until_exclusive(self, *ends: str) -> tuple[str, str]:
        """ Read until but does not consume the ending. """
        a, sep = self.read_until(*ends)
        self.column -= len(sep) if sep != '\n' else 0
        return a, sep


def code_line_done(state: _ParseState):
    state.skip_whitespace()
    if state.try_pop('#'):
        state.skip_line()
        return
    state.line_done()


def parse_type(state: _ParseState) -> Type:
    name, _ = state.read_until_exclusive(
        ',', ')', '=', ':', '[', ']', '|', '\n')
    name = name.strip()
    generics = ()
    if state.try_pop('['):
        generics = []
        while True:
            state.skip_whitespace()
            generics.append(parse_type(state))
            if state.try_pop(']'):
                break
            state.pop(',')
        generics = tuple(generics)
    lhs = Type(text=name, args=tuple(generics))
    state.skip_whitespace()
    if state.try_pop('|'):
        state.skip_whitespace()
        rhs = parse_type(state)
        return Type(text='Union', args=(lhs, rhs))
    else:
        return lhs


def parse_param(state: _ParseState) -> Param:
    name, _ = state.read_until_exclusive(':', '=', ',', ')', '\n')
    name = name.strip()
    typ = None
    has_default = False
    state.skip_whitespace()
    if state.try_pop(':'):
        typ = parse_type(state)
    state.skip_whitespace()
    if state.try_pop('='):
        state.skip_whitespace()
        # Good enough for now...
        state.try_pop('()')
        state.read_until_exclusive(',', ')', '\n')
        has_default = True
    return Param(
        name=name,
        typ=typ,
        has_default=has_default,
    )


PREFIXES_TO_SKIP_LINE_OF = {
    'if ',
    'elif ',
    'else:',
    '#',
    'from ',
    'import ',
    'async ',
}


def parse(
    content: str,
    debug: bool = False,
) -> File:
    state = _ParseState(content)
    members = []

    def add(member: Class | Func | Var):
        members.append(member)

    def inside_class(name: str, inherits: tuple[Type, ...]):
        # Just un-indent everything, and parse it like a fucking file!
        # Super hacky and bad error reports. Do I care?? I said do I care???
        lines: list[tuple[int, str]] = []
        while True:
            if not state.is_valid():
                break
            if state.rest_of_line().strip() == '':
                state.skip_line()
                continue
            indent = state.pop_indent()
            if indent == 0:
                break
            lines.append((indent, state.rest_of_line()))
            state.skip_line()
        # Now lines is a list of (indent, line-without-indent)
        min_indent = min((indent for indent, _ in lines), default=4)
        reindented_lines = [
            ' ' * (indent - min_indent) + line for indent, line in lines]
        inner_content = '\n'.join(reindented_lines)
        inner_file = parse(inner_content, debug=debug)
        add(Class(
            name=name,
            inherits=inherits,
            members=inner_file.members,
        ))

    while True:
        if not state.is_valid():
            break

        print(f"{state.row + 1: 4}  {state.rest_of_line()}") if debug else None

        indent = state.pop_indent()

        if state.try_pop('class '):
            name, sep = state.read_until(':', '(')
            name = name.strip()
            inherits = (Type.obj(),)
            if sep == '(':
                inherits = []
                while True:
                    state.skip_whitespace()
                    t = parse_type(state)
                    inherits.append(t)
                    state.try_pop(',')
                    if state.try_pop('):'):
                        break
                inherits = tuple(inherits)
                state.skip_whitespace()
                state.try_pop('...')
                code_line_done(state)
            inside_class(name, inherits)
        elif state.try_pop('def '):
            name, _ = state.read_until('(')
            params = []
            ret_type = None
            while True:
                state.skip_whitespace()
                state.try_line_done()
                if state.try_pop(')'):
                    break
                param = parse_param(state)
                state.try_pop(',')
                state.try_line_done()
                params.append(param)

            state.skip_whitespace()
            if state.try_pop('->'):
                state.skip_whitespace()
                ret_type = parse_type(state)

            state.pop(': ...')

            code_line_done(state)
            add(Func(
                name=name.strip(),
                params=tuple(params),
                returns=ret_type or Type.none(),
            ))
        elif any(state.try_pop(x) for x in PREFIXES_TO_SKIP_LINE_OF):
            state.skip_line()
        elif '=' in state.rest_of_line():
            # Type variable? for now skip
            state.skip_line()
        elif ':' in state.rest_of_line():
            name, _ = state.read_until(':')
            name = name.strip()
            typ = parse_type(state)
            code_line_done(state)
            add(Var(
                name=name,
                typ=typ,
            ))
        else:
            state.skip_line()

    return File(
        members=members,
    )


def main():
    with open("builtins.pyi", 'r') as f:
        content = f.read()

    r = parse(content, debug='debug' in argv)
    for member in r.members:
        print(member)


if __name__ == '__main__':
    main()
