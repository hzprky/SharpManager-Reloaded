Regressionstest SharpManager Reloaded 0.9.0

# 1. PC-1251

## Receive CSAVE

- CSAVE auf dem PC-1251. Programm geladen, prod_1251.tap und korrekte Umwandlung in prod_1251.bas.

- CSAVE M "RSV";&B800,&B82F. Speicherbereich als .tap geladen. Leider keine .bin Datei erzeugt. Der Mechanismus zur Übergabe/Dekodierung des Dateinamens scheint nicht zu funktionieren.

- Hexdump der progm_1251.tap:

```
    00000000: 26 00 00 00 00 66 36 26 5F 31 00 00 00 06 8B 00  &....f6&_1......
    00000010: 00 F2 2A F4 B0 1E F1 B7 ED B6 E3 8C B6 F6 B6 1E  ..*.............
    00000020: EC B7 1E E1 1C B7 5D 12 F3 B6 5D 12 00 7B 00 00  ......]...]..{..
    00000030: 00 00 00 00 00 00 7B 00 00 00 00 00 00 00 00 7B  ......{........{
    00000040: 00 00 00 00 00 00 00 00 7B F0                    ........{.
```
Zur Erläuterung: der gespeicherte Bereich von &B800 bus &B82F ist der RSV Speicher. Es waren zwei Keys definiert:

1. A:CLOAD M"
2. S:CSAVE M"

- Token für CLOAD ist &B7 und Token für CSAVE ist &B6. Tastencode für A ist &E1 und für S ist &F3.
- Leider sind keine weiteren Unterlagen über den Aufbau vorhanden. Die Token kann ich finden, der Rest erschließt sich mir nicht, vielleicht hast DU da noch bessere/weiterführende Informationen

## Send .tap

- CLOAD auf dem PC-1251 .tap der Basic-Datei hat funktioniert
- CLOAD M auf dem PC-1251 .bas der Basic-Datei hat funktioniert

## Send .bas

- CLOAD auf dem PC-1251 .bas der Basic-Datei hat funktioniert

## Send .bin

- konnte mangels .bin File nicht getestet werden.

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

## Offen

- Umwandlung eines Maschinenprogramms oder Binärfiles in einen Binärfile mit Header. Die Funktion wäre wichtig, wenn man Maschinenprogramme vom PC-1251 analysieren möchte. Umgekehrt genauso, wenn ich ein Maschinenprogramm auf dem PC schreibe und dann auf den 1251 übertragen möchte, fehlt aktuell der Weg dazu.

# 2. PC-1260/61/62

Da die drei Modelle identisch sind, sich nur durch den Speicher unterscheiden, wird hier auf alle referenziert aber nur mit dem PC-1262 getestet.

## Receive CSAVE

- CSAVE auf dem PC-1262. Programm geladen, prod_1262.tap und korrekte Umwandlung in prod_1262.bas.
- CSAVEM "RSV";&65D0,&65FF auf dem PC-1262. Der Dateiname wird korrekt erkannt und die Datei als .tap und .bin korrekt gespeichert.

## Send .tap

- CLOAD M und CLOAD funktionieren beide Möglichkeiten (.tap eines Basic- und eines Binärfiles)

## Send .bas

- CLOAD "AB" auf dem PC-1262. Send .bas mit angegebenem Namen "AB" hat funktioniert

## Send .bin

- CLOAD M auf dem 1262 mit und ohne optionalem Dateinamen funktionieren.

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

# 3. PC-1360

## Receive CSAVE

- CSAVE "1360" auf dem PC-1360. Programm geladen, prod_1360.tap und korrekte Umwandlung in prod_1360.bas. Mechanismus zur Übergabe des optional Dateinamens hat ebenfalls funktioniert.
- CSAVEM "RSV";&FF3F,&FFDF auf dem PC-1262. Der Dateiname wird korrekt erkannt und die Datei als .tap und .bin korrekt gespeichert.

## Send .tap

- CLOAD M und CLOAD funktionieren beide Möglichkeiten (.tap eines Basic- und eines Binärfiles)

## Send .bas

- CLOAD "AB" auf dem PC-1360. Send .bas mit angegebenem Namen "AB" hat funktioniert

## Send .bin

- CLOAD M auf dem 1360 mit und ohne optionalem Dateinamen funktionieren

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

# 4. PC-1401/1402

Da beide Geräte identisch sind, außer mit unterschiedlichem RAM ausgestattet, wird hier nur der 1401 zum Testen verwendet.

## Receive CSAVE

- CSAVE "1401" auf dem PC-1401. Programm geladen, prod_1401.tap und korrekte Umwandlung in prod_1401.bas. Mechanismus zur Übergabe des optional Dateinamens hat ebenfalls funktioniert.
- CSAVEM "VAR";&45D0,&469F auf dem PC-1401. Der Dateiname wird korrekt erkannt und die Datei als .tap und .bin korrekt gespeichert.

## Send .tap

- CLOAD M und CLOAD funktionieren beide Möglichkeiten (.tap eines Basic- und eines Binärfiles)

## Send .bas

- CLOAD "AB" auf dem PC-1401. Send .bas mit angegebenem Namen "1401" hat funktioniert

## Send .bin

- CLOAD M auf dem 1401 mit und ohne optionalem Dateinamen funktionieren

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

# 5. PC-1403/H

Da beide Geräte identisch sind, außer mit unterschiedlichem RAM ausgestattet, wird hier nur der 1403H zum Testen verwendet.

## Receive CSAVE

- CSAVE "1403" auf dem PC-1403. Programm geladen, prod_1403.tap und korrekte Umwandlung in prod_1403.bas. Mechanismus zur Übergabe des optional Dateinamens hat ebenfalls funktioniert.
- CSAVEM "VAR";&FB10,&FBDF auf dem PC-1403. Der Dateiname wird korrekt erkannt und die Datei als .tap und .bin korrekt gespeichert.

## Send .tap

- CLOAD M und CLOAD funktionieren beide Möglichkeiten (.tap eines Basic- und eines Binärfiles)

## Send .bas

- CLOAD "AB" auf dem PC-1403. Send .bas mit angegebenem Namen "1403" hat funktioniert

## Send .bin

- CLOAD M auf dem 1403 mit und ohne optionalem Dateinamen funktionieren

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

# 6. PC-1460

## Receive CSAVE

- CSAVE "1460" auf dem PC-1460. Programm geladen, prod_1460.tap und korrekte Umwandlung in prod_1460.bas. Mechanismus zur Übergabe des optional Dateinamens hat ebenfalls funktioniert.
- CSAVEM "VAR";&FB10,&FBDF auf dem PC-1460. Der Dateiname wird korrekt erkannt und die Datei als .tap und .bin korrekt gespeichert.

## Send .tap

- CLOAD M und CLOAD funktionieren beide Möglichkeiten (.tap eines Basic- und eines Binärfiles)

## Send .bas

- CLOAD "AB" auf dem PC-1460. Send .bas mit angegebenem Namen "1460" hat funktioniert

## Send .bin

- CLOAD M auf dem 1460 mit und ohne optionalem Dateinamen funktionieren

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

## Offen

- beim Send .bas Dialog taucht noch der Text "RUN Mode", der obsolet ist. Da die CLOAD/CSAVE KOmmandos in allen Modi funktionieren.

# 7. PC-E500

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

## CE-140F Funktionen

LOAD und SAVE getestet, die Filefunktionen wurden nicht getestet. Ich gehe aber davon aus, dass diese auch funktionieren. Falls Du einen Test für notwendig erachtest, würde ich das exemplarisch durchführen. Am 1403H wurden genau diese funktionen ausgiebig getestet. 

# 8. PC-E220

## LLIST

- hat funktioniert

## LPRINT

- hat funktioniert

## CE-140F Funktionen

Der E220 kann mit dem CE-140F Protokoll nicht umgehen. Ist wohl eine neuere Sparvariante der Serie.


# 9. generell offen

## Offen

- beim Send .bas Dialog taucht noch der Text "RUN Mode", der obsolet ist. Da die CLOAD/CSAVE Kommandos in allen Modi funktionieren. Bitte entsprechend ändern in "On the pocket computer enter CLOAD (or CLOAD "NAME" if you give a program name), then click OK to send."

