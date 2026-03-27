import re

import gevent
import gevent.lock
import requests

PROFILE = "https://steamcommunity.com/profiles/{}/"
FLAG = re.compile(r'class="profile_flag"[^>]*/countryflags/(\w\w)\.gif')
REGIONS = {
    "Africa": """DZ Algeria, AO Angola, BJ Benin, BW Botswana, BF Burkina Faso, BI Burundi, CM Cameroon, CV Cape Verde,
        CF Central African Republic, TD Chad, KM Comoros, CG Congo, CD Congo (DRC), DJ Djibouti, EG Egypt,
        GQ Equatorial Guinea, ER Eritrea, SZ Eswatini, ET Ethiopia, GA Gabon, GM Gambia, GH Ghana, GN Guinea,
        GW Guinea-Bissau, CI Ivory Coast, KE Kenya, LS Lesotho, LR Liberia, LY Libya, MG Madagascar, MW Malawi,
        ML Mali, MR Mauritania, MU Mauritius, YT Mayotte, MA Morocco, MZ Mozambique, NA Namibia, NE Niger, NG Nigeria,
        RE Réunion, RW Rwanda, SH Saint Helena, ST São Tomé and Príncipe, SN Senegal, SC Seychelles, SL Sierra Leone,
        SO Somalia, ZA South Africa, SS South Sudan, SD Sudan, TZ Tanzania, TG Togo, TN Tunisia, UG Uganda,
        EH Western Sahara, ZM Zambia, ZW Zimbabwe""",
    "Antarctica": """AQ Antarctica, BV Bouvet Island, TF French Southern Territories, HM Heard and McDonald Islands,
        GS South Georgia""",
    "Asia": """AF Afghanistan, AM Armenia, AZ Azerbaijan, BD Bangladesh, BT Bhutan, IO British Indian Ocean Territory,
        BN Brunei, KH Cambodia, CN China, GE Georgia, HK Hong Kong, IN India, ID Indonesia, JP Japan, KZ Kazakhstan,
        KG Kyrgyzstan, LA Laos, MO Macao, MY Malaysia, MV Maldives, MN Mongolia, MM Myanmar, NP Nepal, KP North Korea,
        PK Pakistan, PH Philippines, SG Singapore, KR South Korea, LK Sri Lanka, TW Taiwan, TJ Tajikistan, TH Thailand,
        TL Timor-Leste, TM Turkmenistan, UZ Uzbekistan, VN Vietnam""",
    "Europe": """AX Åland Islands, AL Albania, AD Andorra, AT Austria, BY Belarus, BE Belgium,
        BA Bosnia and Herzegovina, BG Bulgaria, HR Croatia, CY Cyprus, CZ Czechia, DK Denmark, EE Estonia,
        FO Faroe Islands, FI Finland, FR France, DE Germany, GI Gibraltar, GR Greece, GG Guernsey, HU Hungary,
        IS Iceland, IE Ireland, IM Isle of Man, IT Italy, JE Jersey, XK Kosovo, LV Latvia, LI Liechtenstein,
        LT Lithuania, LU Luxembourg, MT Malta, MD Moldova, MC Monaco, ME Montenegro, NL Netherlands,
        MK North Macedonia, NO Norway, PL Poland, PT Portugal, RO Romania, RU Russia, SM San Marino, RS Serbia,
        SK Slovakia, SI Slovenia, ES Spain, SJ Svalbard and Jan Mayen, SE Sweden, CH Switzerland, TR Türkiye,
        UA Ukraine, GB United Kingdom, VA Vatican City""",
    "Middle East": """BH Bahrain, IR Iran, IQ Iraq, IL Israel, JO Jordan, KW Kuwait, LB Lebanon, OM Oman, PS Palestine,
        QA Qatar, SA Saudi Arabia, SY Syria, AE United Arab Emirates, YE Yemen""",
    "North America": """AI Anguilla, AG Antigua and Barbuda, AW Aruba, BS Bahamas, BB Barbados, BZ Belize, BM Bermuda,
        BQ Bonaire, VG British Virgin Islands, CA Canada, KY Cayman Islands, CR Costa Rica, CU Cuba, CW Curaçao,
        DM Dominica, DO Dominican Republic, SV El Salvador, GL Greenland, GD Grenada, GP Guadeloupe, GT Guatemala,
        HT Haiti, HN Honduras, JM Jamaica, MQ Martinique, MX Mexico, MS Montserrat, NI Nicaragua, PA Panama,
        PR Puerto Rico, BL Saint Barthélemy, KN Saint Kitts and Nevis, LC Saint Lucia, MF Saint Martin,
        PM Saint Pierre and Miquelon, VC Saint Vincent and the Grenadines, SX Sint Maarten, TT Trinidad and Tobago,
        TC Turks and Caicos Islands, US United States, VI US Virgin Islands""",
    "Oceania": """AS American Samoa, AU Australia, CX Christmas Island, CC Cocos Islands, CK Cook Islands, FJ Fiji,
        PF French Polynesia, GU Guam, KI Kiribati, MH Marshall Islands, FM Micronesia, NR Nauru, NC New Caledonia,
        NZ New Zealand, NU Niue, NF Norfolk Island, MP Northern Mariana Islands, PW Palau, PG Papua New Guinea,
        PN Pitcairn Islands, WS Samoa, SB Solomon Islands, TK Tokelau, TO Tonga, TV Tuvalu, UM US Outlying Islands,
        VU Vanuatu, WF Wallis and Futuna""",
    "South America": """AR Argentina, BO Bolivia, BR Brazil, CL Chile, CO Colombia, EC Ecuador, FK Falkland Islands,
        GF French Guiana, GY Guyana, PY Paraguay, PE Peru, SR Suriname, UY Uruguay, VE Venezuela""",
}
REGIONS = {region: dict(re.split(r"\s+", country.strip(), maxsplit=1) for country in text.split(","))
           for region, text in REGIONS.items()}
NAMES = {code: name for names in REGIONS.values() for code, name in names.items()}

# Steam refuses many requests at once.
one_at_a_time = gevent.lock.Semaphore()

def parse(entries):
    """Returns the codes of all countries and regions in a list and the entries that are neither."""
    codes, unknown = set(), []
    regions = {region.casefold(): set(names) for region, names in REGIONS.items()}
    names = {name.casefold(): {code} for code, name in NAMES.items()}
    for entry in entries:
        found = regions.get(entry.casefold()) or names.get(entry.casefold()) or {entry.upper()} & NAMES.keys()
        codes |= found
        if not found:
            unknown.append(entry)
    return codes, unknown

def shorten(codes):
    """The opposite of parse(), whole regions get their own name."""
    entries = []
    for region, names in REGIONS.items():
        entries += [region] if names.keys() <= codes else [code for code in names if code in codes]
    return entries

def find(steam_id):
    """Returns the code of the country on a public profile, nothing if there is none."""
    for pause in (5, 30, 0):
        with one_at_a_time:
            try:
                page = requests.get(PROFILE.format(steam_id), timeout=10)
                if page.ok:
                    flag = FLAG.search(page.text)
                    return flag[1].upper() if flag else ""
            except requests.RequestException:
                pass
        gevent.sleep(pause)
    return ""
