"""Fundamental research engine: universe, statements, valuation, forecasts.

This package is independent of the intraday IBEX signal engine in
``src/analytics``.  It answers a different question: *what is the business
worth, and is the share price above or below that?*

    universe → quotes + statements + prices → fundamentals → valuation
             → scores → trend → forecast → plain-language readings
"""
