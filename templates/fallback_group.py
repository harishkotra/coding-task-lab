class FallbackGroup(Group):
    """Route an unknown command word to a registered fallback command."""

    def __init__(self, *args: t.Any, fallback_command: str | None = None, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        if self.chain and fallback_command is not None:
            raise ValueError("FallbackGroup cannot combine a fallback with chain mode")
        self.fallback_command = fallback_command

    def resolve_command(
        self, ctx: Context, args: list[str]
    ) -> tuple[str | None, Command | None, list[str]]:
        word = args[0]
        if self.fallback_command is None or ctx.resilient_parsing or word.startswith("-"):
            return super().resolve_command(ctx, args)

        command = self.get_command(ctx, word)
        if command is not None:
            return word, command, args[1:]

        if ctx.token_normalize_func is not None:
            normalized_name = ctx.token_normalize_func(word)
            command = self.get_command(ctx, normalized_name)
            if command is not None:
                return normalized_name, command, args[1:]

        fallback = self.get_command(ctx, self.fallback_command)
        if fallback is not None:
            return self.fallback_command, fallback, args
        return super().resolve_command(ctx, args)
