"""What CNBC calls each asset of the Markets section.  The phone asks it for price histories, because a web page may.

Checked by price and by length of history on 17 December 2026.  Assets that are not here have no history there
and use the one that travels with the page.
"""

CNBC = {
    "^IBEX": ".IBEX", "INDC.MC": ".IBEXC", "INDS.MC": ".IBEXS", "^STOXX50E": ".STOXX50E", "^STOXX": ".STOXX", "^GDAXI": ".GDAXI", "^MDAXI": ".MDAXI", "^SDAXI": ".SDAXI", "^TECDAX":
    ".TECDAX", "^FCHI": ".FCHI", "^FTSE": ".FTSE", "^FTMC": ".FTMC", "FTSEMIB.MI": ".FTMIB", "^AEX": ".AEX", "^SSMI": ".SSMI", "^BFX": ".BFX", "PSI20.LS": ".PSI20", "^OMXS30": ".OMXS30",
    "^OMXH25": ".OMXH25", "OBX.OL": ".OBX", "^ISEQ": ".ISEQ", "GD.AT": ".ATG", "^BUX.BD": ".BUX", "XU100.IS": ".XU100", "^GSPC": ".SPX", "^NDX": ".NDX", "^DJI": ".DJI", "^IXIC": ".IXIC",
    "^RUT": ".RUT", "^SP400": ".MID", "^SOX": ".SOX", "^DJT": ".DJT", "^DJU": ".DJU", "^VIX": ".VIX", "^GSPTSE": ".GSPTSE", "^BVSP": ".BVSP", "^MXX": ".MXX", "^N225": ".N225", "^HSI":
    ".HSI", "000001.SS": ".SSEC", "399001.SZ": ".SZI", "^NSEI": ".NSEI", "^AXJO": ".AXJO", "^KS11": ".KS11", "^KQ11": ".KQ11", "^TWII": ".TWII", "^STI": ".STI", "^KLSE": ".KLSE", "^SET.BK":
    ".SETI", "PSEI.PS": ".PSI", "^NZ50": ".NZ50", "^VNINDEX.VN": ".VNI", "TA35.TA": ".TA35", "^CASE30": ".EGX30", "^990100-USD-STRD": ".WORLD", "BZ=F": "@LCO.1", "CL=F": "@CL.1", "NG=F":
    "@NG.1", "RB=F": "@RB.1", "HO=F": "@HO.1", "GC=F": "@GC.1", "SI=F": "@SI.1", "HG=F": "@HG.1", "PL=F": "@PL.1", "PA=F": "@PA.1", "ZC=F": "@C.1", "ZW=F": "@W.1", "ZS=F": "@S.1", "ZL=F":
    "@BO.1", "ZM=F": "@SM.1", "KC=F": "@KC.1", "CC=F": "@CC.1", "SB=F": "@SB.1", "CT=F": "@CT.1", "OJ=F": "@OJ.1", "LE=F": "@LC.1", "GF=F": "@FC.1", "HE=F": "@LH.1", "EURUSD=X": "EUR=",
    "GBPUSD=X": "GBP=", "AUDUSD=X": "AUD=", "NZDUSD=X": "NZD=", "GBPJPY=X": "GBPJPY=", "EURGBP=X": "EURGBP=", "EURJPY=X": "EURJPY=", "EURCHF=X": "EURCHF=", "EURCAD=X": "EURCAD=", "EURAUD=X":
    "EURAUD=", "EURSEK=X": "EURSEK=", "EURNOK=X": "EURNOK=", "EURDKK=X": "EURDKK=", "EURPLN=X": "EURPLN=", "EURCZK=X": "EURCZK=", "EURHUF=X": "EURHUF=", "EURRON=X": "EURRON=", "EURTRY=X":
    "EURTRY=", "EURCNY=X": "EURCNY=", "EURMXN=X": "EURMXN=", "EURBRL=X": "EURBRL=", "CNY=X": "CNY=", "INR=X": "INR=", "MXN=X": "MXN=", "BRL=X": "BRL=", "ARS=X": "ARS=", "CLP=X": "CLP=",
    "COP=X": "COP=", "PEN=X": "PEN=", "TRY=X": "TRY=", "ZAR=X": "ZAR=", "PLN=X": "PLN=", "KRW=X": "KRW=", "SGD=X": "SGD=", "HKD=X": "HKD=", "THB=X": "THB=", "ILS=X": "ILS=", "DX-Y.NYB":
    ".DXY", "BTC-USD": "BTC.CM=", "ETH-USD": "ETH.CM=", "BNB-USD": "BNB.CM=", "XRP-USD": "XRP.CM=", "SOL-USD": "SOL.CM=", "ADA-USD": "ADA.CM=", "DOGE-USD": "DOGE.CM=", "TRX-USD": "TRX.CM=",
    "LINK-USD": "LINK.CM=", "AVAX-USD": "AVAX.CM=", "DOT-USD": "DOT.CM=", "LTC-USD": "LTC.CM=", "VWCE.DE": "VWCE-DE", "SXR8.DE": "SXR8-DE", "SXRV.DE": "SXRV-DE", "EQQQ.DE": "EQQQ-DE",
    "EXSA.DE": "EXSA-DE", "LYXIB.MC": "LYXIB-ES", "EXS1.DE": "EXS1-DE", "IS3N.DE": "IS3N-DE", "ISPA.DE": "ISPA-DE", "IUSN.DE": "IUSN-DE", "XEON.DE": "XEON-DE", "EUNA.DE": "EUNA-DE",
    "VGEA.DE": "VGEA-DE", "QDVE.DE": "QDVE-DE", "VVSM.DE": "VVSM-DE", "IQQH.DE": "IQQH-DE", "DFEN.DE": "DFEN-DE", "RBOT.L": "RBOT-GB", "WTAI.L": "WTAI-GB", "NUKL.DE": "NUKL-DE", "SGLD.L":
    "SGLD-GB", "BTCE.DE": "BTCE-DE", "ES=F": "@SP.1", "NQ=F": "@ND.1", "YM=F": "@DJ.1", "NKD=F": "@NK.1", "ZT=F": "@TU.1", "ZF=F": "@FV.1", "ZN=F": "@TY.1", "ZB=F": "@US.1", "6B=F": "@BP.1",
    "6J=F": "@JY.1", "JPY=X": "JPY=", "CHF=X": "CHF=", "CAD=X": "CAD="
}
SAME = (
    "SPY", "IWM", "EEM", "XAU=", "XAG=", "XPT=", "XPD=", "VOO", "VTI", "QQQ", "DIA", "EFA", "EWP", "EZU", "FXI", "MCHI", "INDA", "EWZ", "EWJ", "SCHD", "VIG", "JEPI", "TLT", "LQD", "HYG", "XLK", "XLF", "XLE",
    "XLV", "SMH", "ARKK", "GLD", "SLV", "IBIT")
DAILY = ("INDC.MC", "INDS.MC", "^MDAXI")              # no prices within the day there
