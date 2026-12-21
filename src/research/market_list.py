"""What the Markets section shows: indices, raw materials, currencies, crypto, ETFs, funds, bonds and futures.

This file is only a catalogue.  Names carry both languages.  Constituents of the
indices live in ``data/world_members.json`` and are refreshed by ``markets.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..i18n import T
from . import futures
from .places import AFRICA, AMERICA, ASIA, EUROPE, REGIONS, WORLD


@dataclass(frozen=True)
class Item:
    symbol: str
    name: str
    kind: str                     # index, future, commodity, fx, crypto, etf, fund, bond, stock
    flag: str = ""                # file name in static/market/flags
    group: str = ""               # region, family of raw material, type of ETF …
    about: str = ""
    top: bool = False             # shown in the first screen
    unit: str = ""                # what one unit of the price means


def _index(symbol: str, name: str, flag: str, region: str, en: str, es: str, top: bool = False) -> Item:
    return Item(symbol, name, "index", flag, region, T(en, es), top)


INDICES = [
    _index("^IBEX", "IBEX 35", "es", EUROPE, "The 35 most traded companies on the Spanish exchange.", "Las 35 empresas más negociadas de la Bolsa española.", True),
    _index("INDC.MC", "IBEX Medium Cap", "es", EUROPE, "The 20 Spanish companies that follow the IBEX 35 in size.", "Las 20 empresas españolas que siguen en tamaño a las del IBEX 35."),
    _index("INDS.MC", "IBEX Small Cap", "es", EUROPE, "Small listed companies in Spain.", "Empresas cotizadas pequeñas de España."),
    _index("^STOXX50E", "Euro Stoxx 50", "eu", EUROPE, "The 50 largest companies of the euro area.", "Las 50 mayores empresas de la zona euro.", True),
    _index("^STOXX", "Stoxx Europe 600", "eu", EUROPE, "600 large, medium and small companies from 17 European countries.",
           "600 empresas grandes, medianas y pequeñas de 17 países europeos.", True),
    _index("^GDAXI", "DAX", "de", EUROPE, "The 40 largest German companies. It counts dividends as reinvested.",
           "Las 40 mayores empresas alemanas. Cuenta los dividendos como reinvertidos.", True),
    _index("^MDAXI", "MDAX", "de", EUROPE, "The 50 German companies that follow the DAX in size.", "Las 50 empresas alemanas que siguen en tamaño a las del DAX."),
    _index("^SDAXI", "SDAX", "de", EUROPE, "The 70 German companies that follow the MDAX in size.", "Las 70 empresas alemanas que siguen en tamaño a las del MDAX."),
    _index("^TECDAX", "TecDAX", "de", EUROPE, "The 30 largest German technology companies.", "Las 30 mayores tecnológicas alemanas."),
    _index("^FCHI", "CAC 40", "fr", EUROPE, "The 40 leading companies on the Paris exchange.", "Las 40 principales empresas de la Bolsa de París.", True),
    _index("^FTSE", "FTSE 100", "gb", EUROPE, "The 100 largest companies on the London exchange.", "Las 100 mayores empresas de la Bolsa de Londres.", True),
    _index("^FTMC", "FTSE 250", "gb", EUROPE, "The 250 companies that follow the FTSE 100, closer to the British economy.",
           "Las 250 empresas que siguen a las del FTSE 100, más ligadas a la economía británica."),
    _index("FTSEMIB.MI", "FTSE MIB", "it", EUROPE, "The 40 largest companies on the Milan exchange.", "Las 40 mayores empresas de la Bolsa de Milán.", True),
    _index("^AEX", "AEX", "nl", EUROPE, "The largest companies on the Amsterdam exchange.", "Las mayores empresas de la Bolsa de Ámsterdam."),
    _index("^SSMI", "SMI", "ch", EUROPE, "The 20 largest Swiss companies.", "Las 20 mayores empresas suizas."),
    _index("^BFX", "BEL 20", "be", EUROPE, "The 20 leading companies on the Brussels exchange.", "Las 20 principales empresas de la Bolsa de Bruselas."),
    _index("PSI20.LS", "PSI", "pt", EUROPE, "The leading companies on the Lisbon exchange.", "Las principales empresas de la Bolsa de Lisboa."),
    _index("^ATX", "ATX", "at", EUROPE, "The 20 leading companies on the Vienna exchange.", "Las 20 principales empresas de la Bolsa de Viena."),
    _index("^OMXS30", "OMX Stockholm 30", "se", EUROPE, "The 30 most traded shares in Stockholm.", "Las 30 acciones más negociadas de Estocolmo."),
    _index("^OMXC25", "OMX Copenhagen 25", "dk", EUROPE, "The 25 leading Danish companies.", "Las 25 principales empresas danesas."),
    _index("^OMXH25", "OMX Helsinki 25", "fi", EUROPE, "The 25 most traded shares in Helsinki.", "Las 25 acciones más negociadas de Helsinki."),
    _index("OBX.OL", "OBX", "no", EUROPE, "The 25 most traded shares in Oslo.", "Las 25 acciones más negociadas de Oslo."),
    _index("^ISEQ", "ISEQ", "ie", EUROPE, "Shares listed in Dublin.", "Acciones cotizadas en Dublín."),
    _index("GD.AT", "Athens General", "gr", EUROPE, "The main index of the Athens exchange.", "El índice principal de la Bolsa de Atenas."),
    _index("WIG20.WA", "WIG20", "pl", EUROPE, "The 20 largest companies on the Warsaw exchange.", "Las 20 mayores empresas de la Bolsa de Varsovia."),
    _index("^BUX.BD", "BUX", "hu", EUROPE, "The main index of the Budapest exchange.", "El índice principal de la Bolsa de Budapest."),
    _index("XU100.IS", "BIST 100", "tr", EUROPE, "The 100 largest companies on the Istanbul exchange.", "Las 100 mayores empresas de la Bolsa de Estambul."),
    _index("^GSPC", "S&P 500", "us", AMERICA, "500 of the largest US companies. The usual measure of the US market.",
           "500 de las mayores empresas de EE. UU. La referencia habitual de ese mercado.", True),
    _index("^NDX", "Nasdaq-100", "us", AMERICA, "The 100 largest non-financial companies on Nasdaq, mostly technology.",
           "Las 100 mayores empresas no financieras del Nasdaq, sobre todo tecnológicas.", True),
    _index("^DJI", "Dow Jones", "us", AMERICA, "30 large US companies, weighted by the price of each share.",
           "30 grandes empresas de EE. UU., ponderadas por el precio de cada acción.", True),
    _index("^IXIC", "Nasdaq Composite", "us", AMERICA, "Every share listed on Nasdaq.", "Todas las acciones cotizadas en el Nasdaq."),
    _index("^RUT", "Russell 2000", "us", AMERICA, "2,000 small US companies.", "2.000 empresas pequeñas de EE. UU.", True),
    _index("^SP400", "S&P MidCap 400", "us", AMERICA, "400 medium-sized US companies.", "400 empresas medianas de EE. UU."),
    _index("^SOX", "PHLX Semiconductor", "us", AMERICA, "The 30 largest chip companies listed in the United States.",
           "Las 30 mayores empresas de semiconductores cotizadas en EE. UU."),
    _index("^DJT", "Dow Jones Transport", "us", AMERICA, "20 US transport companies.", "20 empresas de transporte de EE. UU."),
    _index("^DJU", "Dow Jones Utilities", "us", AMERICA, "15 US electricity, gas and water companies.", "15 empresas de electricidad, gas y agua de EE. UU."),
    _index("^VIX", "VIX", "us", AMERICA, "The swings that options on the S&P 500 expect over the next month. High means fear.",
           "Las oscilaciones que esperan las opciones del S&P 500 para el próximo mes. Alto significa miedo.", True),
    _index("^GSPTSE", "S&P/TSX", "ca", AMERICA, "The main index of the Toronto exchange.", "El índice principal de la Bolsa de Toronto."),
    _index("^BVSP", "Bovespa", "br", AMERICA, "The most traded shares in São Paulo.", "Las acciones más negociadas de São Paulo."),
    _index("^MXX", "S&P/BMV IPC", "mx", AMERICA, "The 35 most traded shares in Mexico.", "Las 35 acciones más negociadas de México."),
    _index("^N225", "Nikkei 225", "jp", ASIA, "225 large Japanese companies, weighted by the price of each share.",
           "225 grandes empresas japonesas, ponderadas por el precio de cada acción.", True),
    _index("^HSI", "Hang Seng", "hk", ASIA, "The largest companies on the Hong Kong exchange.", "Las mayores empresas de la Bolsa de Hong Kong.", True),
    _index("000001.SS", "Shanghai Composite", "cn", ASIA, "Every share listed in Shanghai.", "Todas las acciones cotizadas en Shanghái.", True),
    _index("000300.SS", "CSI 300", "cn", ASIA, "The 300 largest shares in Shanghai and Shenzhen.", "Las 300 mayores acciones de Shanghái y Shenzhen."),
    _index("399001.SZ", "Shenzhen Component", "cn", ASIA, "500 large shares listed in Shenzhen.", "500 grandes acciones cotizadas en Shenzhen."),
    _index("^NSEI", "Nifty 50", "in", ASIA, "The 50 leading companies in India.", "Las 50 principales empresas de la India."),
    _index("^BSESN", "Sensex", "in", ASIA, "30 large companies on the Bombay exchange.", "30 grandes empresas de la Bolsa de Bombay."),
    _index("^AXJO", "S&P/ASX 200", "au", ASIA, "The 200 largest companies in Australia.", "Las 200 mayores empresas de Australia."),
    _index("^KS11", "KOSPI", "kr", ASIA, "The main index of the South Korean exchange.", "El índice principal de la Bolsa de Corea del Sur."),
    _index("^KQ11", "KOSDAQ", "kr", ASIA, "South Korean technology and growth companies.", "Tecnológicas y empresas de crecimiento de Corea del Sur."),
    _index("^TWII", "Taiwan Weighted", "tw", ASIA, "The main index of the Taiwan exchange.", "El índice principal de la Bolsa de Taiwán."),
    _index("^STI", "Straits Times", "sg", ASIA, "The 30 leading companies in Singapore.", "Las 30 principales empresas de Singapur."),
    _index("^JKSE", "IDX Composite", "id", ASIA, "Every share listed in Indonesia.", "Todas las acciones cotizadas en Indonesia."),
    _index("^KLSE", "FTSE Bursa Malaysia", "my", ASIA, "The 30 largest companies in Malaysia.", "Las 30 mayores empresas de Malasia."),
    _index("^SET.BK", "SET", "th", ASIA, "The main index of the Thai exchange.", "El índice principal de la Bolsa de Tailandia."),
    _index("PSEI.PS", "PSEi", "ph", ASIA, "The 30 leading companies in the Philippines.", "Las 30 principales empresas de Filipinas."),
    _index("^NZ50", "S&P/NZX 50", "nz", ASIA, "The 50 largest companies in New Zealand.", "Las 50 mayores empresas de Nueva Zelanda."),
    _index("^VNINDEX.VN", "VN-Index", "vn", ASIA, "Every share listed in Ho Chi Minh City.", "Todas las acciones cotizadas en Ciudad Ho Chi Minh."),
    _index("TA35.TA", "TA-35", "il", AFRICA, "The 35 largest companies on the Tel Aviv exchange.", "Las 35 mayores empresas de la Bolsa de Tel Aviv."),
    _index("^TASI.SR", "Tadawul", "sa", AFRICA, "The main index of the Saudi exchange.", "El índice principal de la Bolsa de Arabia Saudí."),
    _index("^CASE30", "EGX 30", "eg", AFRICA, "The 30 most traded shares in Egypt.", "Las 30 acciones más negociadas de Egipto."),
    _index("^J203.JO", "JSE All Share", "za", AFRICA, "The main index of the South African exchange.", "El índice principal de la Bolsa de Sudáfrica."),
    _index("^990100-USD-STRD", "MSCI World", "un", WORLD, "Large and medium companies from 23 developed countries. Updated once a day.",
           "Empresas grandes y medianas de 23 países desarrollados. Se actualiza una vez al día."),
]

ENERGY, METALS, GRAINS, SOFTS, CATTLE = (T("Energy", "Energía"), T("Metals", "Metales"), T("Grains", "Cereales"), T("Other crops", "Otros cultivos"),
                                         T("Livestock", "Ganado"))
COMMODITY_GROUPS = (ENERGY, METALS, GRAINS, SOFTS, CATTLE)
_BARREL, _OUNCE, _POUND, _BUSHEL = (T("dollars per barrel", "dólares por barril"), T("dollars per ounce", "dólares por onza"),
                                    T("US cents per pound", "centavos de dólar por libra"), T("US cents per bushel", "centavos de dólar por bushel"))


def _raw(symbol: str, en: str, es: str, group: str, unit: str, top: bool = False) -> Item:
    return Item(symbol, T(en, es), "commodity", "", group, "", top, unit)


COMMODITIES = [
    _raw("BZ=F", "Brent oil", "Petróleo Brent", ENERGY, _BARREL, True),
    _raw("CL=F", "WTI oil", "Petróleo WTI", ENERGY, _BARREL, True),
    _raw("NG=F", "Natural gas", "Gas natural", ENERGY, T("dollars per million BTU", "dólares por millón de BTU"), True),
    _raw("TTF=F", "Natural gas, Europe (TTF)", "Gas natural, Europa (TTF)", ENERGY, T("euros per MWh", "euros por MWh"), True),
    _raw("RB=F", "Petrol", "Gasolina", ENERGY, T("dollars per gallon", "dólares por galón")),
    _raw("HO=F", "Heating oil", "Gasóleo de calefacción", ENERGY, T("dollars per gallon", "dólares por galón")),
    _raw("XAU=", "Gold, spot", "Oro, al contado", METALS, _OUNCE, True),
    _raw("XAG=", "Silver, spot", "Plata, al contado", METALS, _OUNCE, True),
    _raw("XPT=", "Platinum, spot", "Platino, al contado", METALS, _OUNCE),
    _raw("XPD=", "Palladium, spot", "Paladio, al contado", METALS, _OUNCE),
    _raw("GC=F", "Gold, future", "Oro, futuro", METALS, _OUNCE),
    _raw("SI=F", "Silver, future", "Plata, futuro", METALS, _OUNCE),
    _raw("HG=F", "Copper", "Cobre", METALS, T("dollars per pound", "dólares por libra"), True),
    _raw("PL=F", "Platinum, future", "Platino, futuro", METALS, _OUNCE),
    _raw("PA=F", "Palladium, future", "Paladio, futuro", METALS, _OUNCE),
    _raw("ALI=F", "Aluminium", "Aluminio", METALS, T("dollars per tonne", "dólares por tonelada")),
    _raw("HRC=F", "Steel", "Acero", METALS, T("dollars per short ton", "dólares por tonelada corta")),
    _raw("ZC=F", "Corn", "Maíz", GRAINS, _BUSHEL),
    _raw("ZW=F", "Wheat", "Trigo", GRAINS, _BUSHEL, True),
    _raw("KE=F", "Hard wheat", "Trigo duro", GRAINS, _BUSHEL),
    _raw("ZS=F", "Soybeans", "Soja", GRAINS, _BUSHEL),
    _raw("ZL=F", "Soybean oil", "Aceite de soja", GRAINS, _POUND),
    _raw("ZM=F", "Soybean meal", "Harina de soja", GRAINS, T("dollars per short ton", "dólares por tonelada corta")),
    _raw("ZO=F", "Oats", "Avena", GRAINS, _BUSHEL),
    _raw("ZR=F", "Rice", "Arroz", GRAINS, T("dollars per hundredweight", "dólares por quintal")),
    _raw("KC=F", "Coffee", "Café", SOFTS, _POUND),
    _raw("CC=F", "Cocoa", "Cacao", SOFTS, T("dollars per tonne", "dólares por tonelada")),
    _raw("SB=F", "Sugar", "Azúcar", SOFTS, _POUND),
    _raw("CT=F", "Cotton", "Algodón", SOFTS, _POUND),
    _raw("OJ=F", "Orange juice", "Zumo de naranja", SOFTS, _POUND),
    _raw("LBR=F", "Lumber", "Madera", SOFTS, T("dollars per thousand board feet", "dólares por mil pies tablares")),
    _raw("LE=F", "Live cattle", "Ganado vacuno", CATTLE, _POUND),
    _raw("GF=F", "Feeder cattle", "Ganado de engorde", CATTLE, _POUND),
    _raw("HE=F", "Lean hogs", "Cerdo magro", CATTLE, _POUND),
]

MAJOR, EURO, EMERGING = (T("Main pairs", "Principales"), T("Against the euro", "Frente al euro"), T("Emerging currencies", "Monedas emergentes"))
FX_GROUPS = (MAJOR, EURO, EMERGING)


def _pair(symbol: str, base: str, quote: str, group: str, top: bool = False) -> Item:
    return Item(symbol, f"{base}/{quote}", "fx", "", group, "", top, quote)


FX = [
    _pair("EURUSD=X", "EUR", "USD", MAJOR, True), _pair("GBPUSD=X", "GBP", "USD", MAJOR, True), _pair("JPY=X", "USD", "JPY", MAJOR, True),
    _pair("CHF=X", "USD", "CHF", MAJOR, True), _pair("AUDUSD=X", "AUD", "USD", MAJOR), _pair("CAD=X", "USD", "CAD", MAJOR),
    _pair("NZDUSD=X", "NZD", "USD", MAJOR), _pair("GBPJPY=X", "GBP", "JPY", MAJOR),
    _pair("EURGBP=X", "EUR", "GBP", EURO, True), _pair("EURJPY=X", "EUR", "JPY", EURO, True), _pair("EURCHF=X", "EUR", "CHF", EURO, True),
    _pair("EURCAD=X", "EUR", "CAD", EURO), _pair("EURAUD=X", "EUR", "AUD", EURO), _pair("EURSEK=X", "EUR", "SEK", EURO), _pair("EURNOK=X", "EUR", "NOK", EURO),
    _pair("EURDKK=X", "EUR", "DKK", EURO), _pair("EURPLN=X", "EUR", "PLN", EURO), _pair("EURCZK=X", "EUR", "CZK", EURO), _pair("EURHUF=X", "EUR", "HUF", EURO),
    _pair("EURRON=X", "EUR", "RON", EURO), _pair("EURTRY=X", "EUR", "TRY", EURO), _pair("EURCNY=X", "EUR", "CNY", EURO), _pair("EURMXN=X", "EUR", "MXN", EURO),
    _pair("EURBRL=X", "EUR", "BRL", EURO), _pair("EURMAD=X", "EUR", "MAD", EURO),
    _pair("CNY=X", "USD", "CNY", EMERGING), _pair("INR=X", "USD", "INR", EMERGING), _pair("MXN=X", "USD", "MXN", EMERGING), _pair("BRL=X", "USD", "BRL", EMERGING),
    _pair("ARS=X", "USD", "ARS", EMERGING), _pair("CLP=X", "USD", "CLP", EMERGING), _pair("COP=X", "USD", "COP", EMERGING), _pair("PEN=X", "USD", "PEN", EMERGING),
    _pair("TRY=X", "USD", "TRY", EMERGING), _pair("ZAR=X", "USD", "ZAR", EMERGING), _pair("PLN=X", "USD", "PLN", EMERGING), _pair("KRW=X", "USD", "KRW", EMERGING),
    _pair("SGD=X", "USD", "SGD", EMERGING), _pair("HKD=X", "USD", "HKD", EMERGING), _pair("THB=X", "USD", "THB", EMERGING), _pair("ILS=X", "USD", "ILS", EMERGING),
    Item("DX-Y.NYB", T("Dollar index", "Índice dólar"), "fx", "us", MAJOR, T("The dollar against six large currencies.", "El dólar frente a seis grandes monedas."), True),
]
CROSS = ("EUR", "USD", "GBP", "JPY", "CHF", "CAD", "AUD", "CNY")         # the table of currencies against each other
FLAG_OF = {"EUR": "eu", "USD": "us", "GBP": "gb", "JPY": "jp", "CHF": "ch", "AUD": "au", "CAD": "ca", "NZD": "nz", "SEK": "se", "NOK": "no", "DKK": "dk", "PLN": "pl",
           "CZK": "cz", "HUF": "hu", "RON": "ro", "TRY": "tr", "CNY": "cn", "MXN": "mx", "BRL": "br", "MAD": "ma", "INR": "in", "ARS": "ar", "CLP": "cl", "COP": "co",
           "PEN": "pe", "ZAR": "za", "KRW": "kr", "SGD": "sg", "HKD": "hk", "THB": "th", "ILS": "il"}

STOCKS, REGION, INCOME, FIXED, THEME, GOLD = (T("Whole world and main indices", "Mundo e índices principales"), T("Regions and countries", "Regiones y países"),
                                              T("Dividends and size", "Dividendo y tamaño"), T("Bonds and cash", "Renta fija y monetarios"),
                                              T("Sectors and themes", "Sectores y temáticos"), T("Gold and crypto", "Oro y cripto"))
ETF_GROUPS = (STOCKS, REGION, INCOME, FIXED, THEME, GOLD)


def _etf(symbol: str, name: str, flag: str, group: str, top: bool = False) -> Item:
    return Item(symbol, name, "etf", flag, group, "", top)


ETFS = [
    _etf("IWDA.AS", "iShares Core MSCI World (Acc)", "un", STOCKS, True), _etf("VWCE.DE", "Vanguard FTSE All-World (Acc)", "un", STOCKS, True),
    _etf("VWRL.AS", "Vanguard FTSE All-World (Dist)", "un", STOCKS), _etf("SXR8.DE", "iShares Core S&P 500 (Acc)", "us", STOCKS, True),
    _etf("VUSA.AS", "Vanguard S&P 500 (Dist)", "us", STOCKS), _etf("SXRV.DE", "iShares Nasdaq 100 (Acc)", "us", STOCKS, True),
    _etf("EQQQ.DE", "Invesco EQQQ Nasdaq-100", "us", STOCKS), _etf("CSX5.AS", "iShares Core Euro Stoxx 50 (Acc)", "eu", STOCKS),
    _etf("EXSA.DE", "iShares Stoxx Europe 600", "eu", STOCKS), _etf("LYXIB.MC", "Amundi IBEX 35 (Dist)", "es", STOCKS, True),
    _etf("SPY", "SPDR S&P 500", "us", STOCKS, True), _etf("VOO", "Vanguard S&P 500", "us", STOCKS), _etf("VTI", "Vanguard Total Stock Market", "us", STOCKS),
    _etf("QQQ", "Invesco QQQ (Nasdaq-100)", "us", STOCKS, True), _etf("DIA", "SPDR Dow Jones", "us", STOCKS), _etf("IWM", "iShares Russell 2000", "us", STOCKS),
    _etf("VEUR.AS", "Vanguard FTSE Developed Europe", "eu", REGION), _etf("EXS1.DE", "iShares Core DAX", "de", REGION),
    _etf("IS3N.DE", "iShares Core MSCI Emerging Markets", "un", REGION), _etf("VFEM.AS", "Vanguard FTSE Emerging Markets", "un", REGION),
    _etf("EEM", "iShares MSCI Emerging Markets", "un", REGION), _etf("EFA", "iShares MSCI EAFE", "un", REGION), _etf("EWP", "iShares MSCI Spain", "es", REGION),
    _etf("EZU", "iShares MSCI Eurozone", "eu", REGION), _etf("FXI", "iShares China Large-Cap", "cn", REGION), _etf("MCHI", "iShares MSCI China", "cn", REGION),
    _etf("INDA", "iShares MSCI India", "in", REGION), _etf("EWZ", "iShares MSCI Brazil", "br", REGION), _etf("EWJ", "iShares MSCI Japan", "jp", REGION),
    _etf("VHYL.AS", "Vanguard FTSE All-World High Dividend", "un", INCOME, True), _etf("TDIV.AS", "VanEck Developed Markets Dividend Leaders", "un", INCOME),
    _etf("ISPA.DE", "iShares Stoxx Global Select Dividend 100", "un", INCOME), _etf("SCHD", "Schwab US Dividend Equity", "us", INCOME),
    _etf("VIG", "Vanguard Dividend Appreciation", "us", INCOME), _etf("JEPI", "JPMorgan Equity Premium Income", "us", INCOME),
    _etf("IUSN.DE", "iShares MSCI World Small Cap", "un", INCOME), _etf("ZPRV.DE", "SPDR MSCI USA Small Cap Value", "us", INCOME),
    _etf("XEON.DE", "Xtrackers EUR Overnight Rate", "eu", FIXED, True), _etf("EUNA.DE", "iShares Core Global Aggregate Bond (EUR hedged)", "un", FIXED),
    _etf("VGEA.DE", "Vanguard Eurozone Government Bond", "eu", FIXED), _etf("IBGS.AS", "iShares Euro Government Bond 1-3 years", "eu", FIXED),
    _etf("TLT", "iShares US Treasury 20+ years", "us", FIXED), _etf("LQD", "iShares Investment Grade Corporate Bond", "us", FIXED),
    _etf("HYG", "iShares High Yield Corporate Bond", "us", FIXED),
    _etf("QDVE.DE", "iShares S&P 500 Information Technology", "us", THEME), _etf("VVSM.DE", "VanEck Semiconductor", "un", THEME, True),
    _etf("IQQH.DE", "iShares Global Clean Energy", "un", THEME), _etf("DFEN.DE", "VanEck Defense", "un", THEME), _etf("RBOT.L", "iShares Automation & Robotics", "un", THEME),
    _etf("WTAI.L", "WisdomTree Artificial Intelligence", "un", THEME), _etf("NUKL.DE", "VanEck Uranium and Nuclear", "un", THEME),
    _etf("XLK", "Technology Select Sector SPDR", "us", THEME), _etf("XLF", "Financial Select Sector SPDR", "us", THEME), _etf("XLE", "Energy Select Sector SPDR", "us", THEME),
    _etf("XLV", "Health Care Select Sector SPDR", "us", THEME), _etf("SMH", "VanEck Semiconductor (US)", "us", THEME), _etf("ARKK", "ARK Innovation", "us", THEME),
    _etf("4GLD.DE", "Xetra-Gold", "de", GOLD, True), _etf("SGLD.L", "Invesco Physical Gold", "gb", GOLD), _etf("GLD", "SPDR Gold Shares", "us", GOLD),
    _etf("SLV", "iShares Silver Trust", "us", GOLD), _etf("IBIT", "iShares Bitcoin Trust", "us", GOLD), _etf("BTCE.DE", "Bitwise Physical Bitcoin", "de", GOLD),
]

INDEXED, VALUE, MIXED, SAFE = (T("Index funds", "Fondos indexados"), T("Funds that choose shares", "Fondos de gestión activa"), T("Mixed funds", "Fondos mixtos"),
                               T("Bonds and money market", "Renta fija y monetarios"))
FUND_GROUPS = (INDEXED, VALUE, MIXED, SAFE)


def _fund(symbol: str, name: str, isin: str, flag: str, group: str, top: bool = False) -> Item:
    return Item(symbol, name, "fund", flag, group, isin, top)


FUNDS = [
    _fund("0P00000WLG.F", "Vanguard Global Stock Index", "IE00B03HD191", "un", INDEXED, True),
    _fund("0P0001CLDK.F", "Fidelity MSCI World Index P", "IE00BYX5NX33", "un", INDEXED, True),
    _fund("LU0996182563.LU", "Amundi Index MSCI World AE", "LU0996182563", "un", INDEXED, True),
    _fund("0P0001XF40.F", "iShares Developed World Index S", "IE000ZYRH0Q7", "un", INDEXED),
    _fund("0P00000SUJ.F", "Vanguard US 500 Stock Index", "IE0032126645", "us", INDEXED, True),
    _fund("0P0001CLDM.F", "Fidelity S&P 500 Index P", "IE00BYX5MX67", "us", INDEXED),
    _fund("LU0996179007.LU", "Amundi S&P 500 Screened Index AE", "LU0996179007", "us", INDEXED),
    _fund("0P000060MS.F", "Vanguard Emerging Markets Stock Index", "IE0031786142", "un", INDEXED),
    _fund("LU0996177134.LU", "Amundi Index MSCI Emerging Markets AE", "LU0996177134", "un", INDEXED),
    _fund("0P00000MO4.F", "Vanguard Eurozone Stock Index", "IE0008248803", "eu", INDEXED),
    _fund("0P00000RN9.F", "Vanguard European Stock Index", "IE0007987708", "eu", INDEXED),
    _fund("0P00012I66.F", "Vanguard Global Small-Cap Index", "IE00B42W3S00", "un", INDEXED),
    _fund("0P00019W2R.F", "Cobas Internacional C", "ES0119199000", "es", VALUE, True), _fund("0P00018W92.F", "Cobas Selección C", "ES0124037005", "es", VALUE),
    _fund("0P00016YQ5.F", "Azvalor Internacional", "ES0112611001", "es", VALUE, True), _fund("0P00016YQ4.F", "Azvalor Iberia", "ES0112616000", "es", VALUE),
    _fund("0P0001572X.F", "Magallanes European Equity M", "ES0159259011", "es", VALUE), _fund("0P0001572U.F", "Magallanes Iberian Equity M", "ES0159201013", "es", VALUE),
    _fund("0P00000P2M.F", "Bestinver Internacional", "ES0114638036", "es", VALUE), _fund("0P00000P2N.F", "Bestinver Bolsa", "ES0147622031", "es", VALUE),
    _fund("0P00011MD7.F", "True Value", "ES0180792006", "es", VALUE), _fund("0P0001DFE8.F", "Horos Value Internacional", "ES0146309002", "es", VALUE),
    _fund("0P0000WEK5.F", "Fundsmith Equity T", "LU0690375182", "gb", VALUE, True), _fund("0P000168OI.F", "Numantia Patrimonio Global", "ES0173311103", "es", VALUE),
    _fund("0P0001CTGR.F", "Baelo Patrimonio", "ES0110407097", "es", MIXED), _fund("0P00000TIV.F", "Cartesio Y", "ES0182527038", "es", MIXED),
    _fund("0P0001BU9D.F", "Dunas Valor Prudente R", "ES0175437005", "es", MIXED),
    _fund("0P00000LRT.F", "Groupama Trésorerie IC", "FR0000989626", "fr", SAFE, True), _fund("0P00000F24.F", "AXA Trésor Court Terme C", "FR0000447823", "fr", SAFE),
    _fund("0P00000WDT.F", "CaixaBank Monetario Rendimiento Platinum", "ES0138045036", "es", SAFE), _fund("0P00000AQG.F", "Schroder ISF Euro Bond C", "LU0106235889", "eu", SAFE),
    _fund("0P00012I69.F", "Vanguard Global Bond Index (EUR hedged)", "IE00B18GC888", "un", SAFE),
]

# Government bonds.  Prices are yields, from CNBC, to the second while the market is open.
COUNTRIES = {"ES": (T("Spain", "España"), "es"), "DE": (T("Germany", "Alemania"), "de"), "FR": (T("France", "Francia"), "fr"), "IT": (T("Italy", "Italia"), "it"),
             "PT": ("Portugal", "pt"), "GR": (T("Greece", "Grecia"), "gr"), "GB": (T("United Kingdom", "Reino Unido"), "gb"), "CH": (T("Switzerland", "Suiza"), "ch"),
             "US": (T("United States", "Estados Unidos"), "us"), "CA": (T("Canada", "Canadá"), "ca"), "MX": (T("Mexico", "México"), "mx"), "BR": (T("Brazil", "Brasil"), "br"),
             "JP": (T("Japan", "Japón"), "jp"), "AU": ("Australia", "au"), "CN": ("China", "cn")}
TERMS = {"ES": "6M 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "DE": "6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "FR": "1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "IT": "6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "PT": "2Y 3Y 5Y 10Y",
         "GR": "2Y 3Y 10Y", "GB": "3M 6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "CH": "2Y 10Y", "US": "3M 6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y", "CA": "3M 6M 1Y 2Y 3Y 5Y 10Y 20Y 30Y",
         "MX": "1Y 3Y 10Y", "BR": "1Y 2Y 10Y", "JP": "3M 6M 2Y 3Y 5Y 10Y 20Y 30Y", "AU": "1Y 2Y 3Y 5Y 7Y 10Y", "CN": "2Y 10Y"}


def years_of(term: str) -> float:
    return int(term[:-1]) / (12 if term[-1] == "M" else 1)


def term_name(term: str) -> str:
    n, month = int(term[:-1]), term[-1] == "M"
    return T(f"{n} {'month' if month else 'year'}{'' if n == 1 else 's'}", f"{n} {'mes' if month else 'año'}{'' if n == 1 else 'es' if month else 's'}")


def bond(symbol: str) -> Item | None:
    country, term = symbol[:2], symbol[2:]
    if term not in TERMS.get(country, "").split():
        return None
    name, flag = COUNTRIES[country]
    where, n, month = name.es if isinstance(name, T) else name, int(term[:-1]), term[-1] == "M"
    return Item(symbol, T(f"{str.__str__(name)} {n}-{'month' if month else 'year'} bond", f"Bono de {where} a {term_name(term).es}"), "bond", flag, name, "",
                term == "10Y" and country in ("ES", "DE", "IT", "US"), "%")


BONDS = [b for c, terms in TERMS.items() for t in terms.split() if (b := bond(c + t))]

FUTURE_BONDS, FUTURE_FX = T("Bond futures", "Futuros de bonos"), T("Currencies and crypto", "Divisas y cripto")
FUTURE_GROUPS = (futures.SHARES_US, futures.SHARES_ES, FUTURE_BONDS, FUTURE_FX)


def _future(symbol: str, en: str, es: str, flag: str, group: str, top: bool = False) -> Item:
    return Item(symbol, T(en, es), "future", flag, group, "", top)


FUTURES = [
    _future("ZT=F", "US 2-year bond future", "Futuro del bono de EE. UU. a 2 años", "us", FUTURE_BONDS),
    _future("ZF=F", "US 5-year bond future", "Futuro del bono de EE. UU. a 5 años", "us", FUTURE_BONDS),
    _future("ZN=F", "US 10-year bond future", "Futuro del bono de EE. UU. a 10 años", "us", FUTURE_BONDS),
    _future("ZB=F", "US 30-year bond future", "Futuro del bono de EE. UU. a 30 años", "us", FUTURE_BONDS),
    _future("6E=F", "Euro future", "Futuro del euro", "eu", FUTURE_FX), _future("6B=F", "Pound future", "Futuro de la libra", "gb", FUTURE_FX),
    _future("6J=F", "Yen future", "Futuro del yen", "jp", FUTURE_FX), _future("BTC=F", "Bitcoin future", "Futuro del bitcoin", "", FUTURE_FX),
    _future("ETH=F", "Ether future", "Futuro del ether", "", FUTURE_FX),
]

CRYPTO_TOP = {"BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "BNB-USD": "BNB", "XRP-USD": "XRP", "SOL-USD": "Solana", "ADA-USD": "Cardano", "DOGE-USD": "Dogecoin",
              "TRX-USD": "TRON", "LINK-USD": "Chainlink", "AVAX-USD": "Avalanche", "DOT-USD": "Polkadot", "LTC-USD": "Litecoin"}
CRYPTO = [Item(s, n, "crypto", "", "", "", i < 6) for i, (s, n) in enumerate(CRYPTO_TOP.items())]

# Exchanges whose shares can be listed by country: Yahoo's region code → its main exchanges, name, flag.
PLACES: dict[str, tuple[tuple[str, ...], str, str]] = {
    "es": (("MCE",), COUNTRIES["ES"][0], "es"), "us": (("NMS", "NYQ", "NGM", "ASE"), COUNTRIES["US"][0], "us"), "de": (("GER",), COUNTRIES["DE"][0], "de"),
    "fr": (("PAR",), COUNTRIES["FR"][0], "fr"), "gb": (("LSE",), COUNTRIES["GB"][0], "gb"), "it": (("MIL",), COUNTRIES["IT"][0], "it"),
    "nl": (("AMS",), T("Netherlands", "Países Bajos"), "nl"), "pt": (("LIS",), "Portugal", "pt"), "be": (("BRU",), T("Belgium", "Bélgica"), "be"),
    "ch": (("EBS",), COUNTRIES["CH"][0], "ch"), "se": (("STO",), T("Sweden", "Suecia"), "se"), "ca": (("TOR",), COUNTRIES["CA"][0], "ca"),
    "mx": (("MEX",), COUNTRIES["MX"][0], "mx"), "br": (("SAO",), COUNTRIES["BR"][0], "br"), "ar": (("BUE",), "Argentina", "ar"), "jp": (("JPX",), COUNTRIES["JP"][0], "jp"),
    "cn": (("SHH", "SHZ"), "China", "cn"), "hk": (("HKG",), "Hong Kong", "hk"), "in": (("NSI",), "India", "in"), "au": (("ASX",), "Australia", "au"),
    "kr": (("KSC", "KOE"), T("South Korea", "Corea del Sur"), "kr"),
}
# Ending of the ticker → flag of its exchange.
FLAG_BY_SUFFIX = {"MC": "es", "DE": "de", "F": "de", "PA": "fr", "L": "gb", "IL": "gb", "MI": "it", "AS": "nl", "LS": "pt", "BR": "be", "SW": "ch", "ST": "se", "CO": "dk", "HE": "fi",
                  "OL": "no", "VI": "at", "IR": "ie", "AT": "gr", "WA": "pl", "IS": "tr", "BD": "hu", "PR": "cz", "TO": "ca", "V": "ca", "NE": "ca", "MX": "mx", "SA": "br",
                  "BA": "ar", "SN": "cl", "T": "jp", "HK": "hk", "SS": "cn", "SZ": "cn", "NS": "in", "BO": "in", "AX": "au", "KS": "kr", "KQ": "kr", "TW": "tw", "TWO": "tw",
                  "SI": "sg", "JK": "id", "KL": "my", "BK": "th", "PS": "ph", "NZ": "nz", "TA": "il", "SR": "sa", "CA": "eg", "JO": "za"}

_MAIN_FUTURES = {"BME:FIE", "EUX:FESX", "EUX:FDAX", "ES=F", "NQ=F", "YM=F", "RTY=F", "NKD=F", "HKX:HSI"}
_followed = [Item(c.symbol, c.name, "future", c.flag, c.group, "", c.symbol in _MAIN_FUTURES) for c in futures.ALL.values()]
INDEX_FUTURES = [i for i in _followed if i.group in REGIONS]
SHARE_FUTURES = [i for i in _followed if i.group not in REGIONS]

ALL: dict[str, Item] = {x.symbol: x for x in (*INDICES, *COMMODITIES, *FX, *CRYPTO, *ETFS, *FUNDS, *FUTURES, *INDEX_FUTURES, *SHARE_FUTURES, *BONDS)}


def find(symbol: str) -> Item | None:
    return ALL.get(symbol)


def flag_of(symbol: str) -> str:
    """The country of the exchange where a share trades."""
    _, dot, tail = symbol.rpartition(".")
    return FLAG_BY_SUFFIX.get(tail, "") if dot else "" if "-USD" in symbol or "=" in symbol else "us"


def flags_of(item: Item) -> list[str]:
    """One flag, or two for a pair of currencies."""
    if item.kind == "fx" and "/" in item.name:
        return [FLAG_OF.get(c, "") for c in str(item.name).split("/")]
    return [item.flag] if item.flag else []
