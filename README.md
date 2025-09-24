# Python PYI Parser

This is a parser for `.pyi` files. Needed this for some project :P
The parser does not understand everything. It tries to get a good balance
between failing on invalid input and allowing things it does not understand.

In particular, some things it does not support:
- `if` conditions.
- Annotations.
