"""Parts of the world by which the markets are listed."""

from __future__ import annotations

from ..i18n import T

EUROPE, AMERICA, ASIA, AFRICA, WORLD = (T("Europe", "Europa"), T("America", "América"), T("Asia and Pacific", "Asia y Pacífico"),
                                        T("Middle East and Africa", "Oriente Próximo y África"), T("World", "Mundo"))
REGIONS = (EUROPE, AMERICA, ASIA, AFRICA, WORLD)
