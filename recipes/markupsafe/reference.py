def join_escaped(separator: str, values: cabc.Iterable[str]) -> Markup:
    """Join text and markup, escaping ordinary strings along the way."""
    return escape(separator).join(values)
