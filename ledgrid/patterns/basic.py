"""Plain patterns that use the colour picked in Home Assistant."""

from . import pattern


@pattern("solid", "The whole grid in the chosen colour", uses_color=True)
def solid(ctx):
    def frame(g, t, dt):
        g.fill(ctx.color)
    return frame
