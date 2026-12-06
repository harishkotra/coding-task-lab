class ConfigFirstOption(Option):
    """Give configured defaults priority over environment values."""

    def value_from_envvar(self, ctx: Context) -> t.Any | None:
        if ctx.default_map is not None and self.name in ctx.default_map:
            return None
        return super().value_from_envvar(ctx)
