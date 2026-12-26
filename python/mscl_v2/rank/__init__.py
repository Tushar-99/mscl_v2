"""Strategy-ranking study (`reports/ranking_protocol.md`): does the simulator rank small-order execution strategies
the way the real market does? The same strategy code runs against the real day replayed with injection (exact queue
position, no reaction) and against four simulators warm-started from the same real book."""
