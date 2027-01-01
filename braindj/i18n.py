"""UI language (no Qt). The Italian text in the code is the key; EN holds its English translation.

tr("Brano: {title}", title=t) -> the text in the current language, formatted. The language is chosen once at
startup (before any window is built): changing it restarts the app.
"""
LANGUAGES = ("system", "it", "en")  # Session.language
_lang = "it"


def resolve(choice: str, system_locale: str) -> str:
    """'system' -> Italian on an Italian system ('it_IT', 'it-CH'...), English anywhere else."""
    if choice in ("it", "en"):
        return choice
    return "it" if system_locale.lower().startswith("it") else "en"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang


def language() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    s = EN.get(text, text) if _lang == "en" else text
    return s.format(**kw) if kw else s


EN: dict[str, str] = {
    # app, engine
    "VirtualDJ non è connesso.": "VirtualDJ is not connected.",
    "Passa prima in modalità manuale (Automix OFF).": "Switch to Manual mode first (Automix OFF).",
    "Metti in pausa entrambi i deck.": "Pause both decks.",
    "Carica un brano su entrambi i deck.": "Load a song on both decks.",
    "Preview: il cursore non è arrivato al punto scelto. Controlla che in VirtualDJ sia attiva la mappatura BrainDJ "
    "aggiornata (Impostazioni → Configurazione guidata).":
        "Preview: the playhead did not reach the chosen point. Check that VirtualDJ uses the up-to-date BrainDJ "
        "mapping (Settings → Setup guide).",
    "Brano non trovato nella libreria: {path}. Passo al brano successivo.":
        "Song not found in the library: {path}. Moving on to the next song.",
    "Brano non trovato nella libreria: {path}": "Song not found in the library: {path}",
    "Brano fuori libreria": "Song not in the library",
    "Caricamento fallito: «{title}» sul Deck {deck}": "Loading failed: “{title}” on Deck {deck}",
    "Caricamento fallito: «{title}» sul Deck {deck}. Passo al brano successivo.":
        "Loading failed: “{title}” on Deck {deck}. Moving on to the next song.",
    # blocks
    "Crossfader": "Crossfader",
    "Avvia entrante": "Start incoming",
    "Pausa uscente": "Pause outgoing",
    "Sync BPM": "Sync BPM",
    "Mel/Vox": "Mel/Vox",
    "Filtro": "Filter",
    "Stem": "Stem",
    "Effetto": "Effect",
    "Loop": "Loop",
    "Key": "Key",
    "Pitch": "Pitch",
    "Pausa deck {deck}": "Pause deck {deck}",
    "Mel/Vox deck {deck} normale": "Mel/Vox deck {deck} normal",
    "Mel/Vox deck {deck} {v:+g} (più voce)": "Mel/Vox deck {deck} {v:+g} (more vocals)",
    "Mel/Vox deck {deck} {v:+g} (più melodia)": "Mel/Vox deck {deck} {v:+g} (more melody)",
    "Effetto {effect} deck {deck} {state}": "Effect {effect} deck {deck} {state}",
    "Crossfader al {pct:g}%": "Crossfader to {pct:g}%",
    "Crossfader al centro": "Crossfader to the center",
    "Crossfader verso il deck {deck}": "Crossfader to deck {deck}",
    "Avvia deck {deck} in sync": "Start deck {deck} in sync",
    "Avvia deck {deck}": "Start deck {deck}",
    "Filtro deck {deck} neutro": "Filter deck {deck} neutral",
    "Filtro deck {deck} {v:+g} (più alti)": "Filter deck {deck} {v:+g} (more treble)",
    "Filtro deck {deck} {v:+g} (più bassi)": "Filter deck {deck} {v:+g} (more bass)",
    "Pitch deck {deck} originale": "Pitch deck {deck} original",
    # deck card, mode switch
    "Pausa": "Pause",
    "Inizio transizione tra {time}": "Transition starts in {time}",
    "IN ONDA": "ON AIR",
    "Brano sconosciuto": "Unknown song",
    "Deck vuoto": "Empty deck",
    "Automix ON: BrainDJ guida VirtualDJ, segue la scaletta e fa le transizioni":
        "Automix ON: BrainDJ drives VirtualDJ, follows the setlist and mixes the transitions",
    "Automix OFF: BrainDJ osserva soltanto, non invia nessun comando a VirtualDJ":
        "Automix OFF: BrainDJ only watches and sends no command to VirtualDJ",
    # main window
    "In attesa": "Waiting",
    "In riproduzione": "Playing",
    "Carico il prossimo": "Loading the next song",
    "Prossimo pronto": "Next song ready",
    "Transizione": "Transition",
    "Problema": "Problem",
    "Mix in ritardo": "Mix late",
    "Impostazioni": "Settings",
    "Ignora": "Dismiss",
    "VirtualDJ connesso": "VirtualDJ connected",
    "VirtualDJ non connesso": "VirtualDJ not connected",
    "BrainDJ osserva soltanto: non invia comandi": "BrainDJ only watches: it sends no commands",
    "Svuota scaletta": "Clear setlist",
    "Vuoi togliere tutti i {n} brani dalla scaletta?\nLe transizioni impostate andranno perse. Quello che sta "
    "suonando in VirtualDJ continua.":
        "Remove all {n} songs from the setlist?\nTheir transitions will be lost. What is playing in VirtualDJ "
        "keeps playing.",
    "Importa playlist": "Import playlist",
    "Testo (*.txt);;Tutti i file (*)": "Text (*.txt);;All files (*)",
    "Aggiunte {n} canzoni alla scaletta.": "Added {n} songs to the setlist.",
    "\n\nNon trovate nella libreria ({n}):\n": "\n\nNot found in the library ({n}):\n",
    "Profilo usato per i brani della scaletta che non hanno ancora una transizione":
        "Profile used for the setlist songs that have no transition yet",
    "Con Preview acceso, il brano uscente riparte questo tempo prima dell'inizio della transizione":
        "With Preview on, the outgoing song restarts this long before the transition begins",
    "ritardi tasti {delay} / {press} ms": "key delays {delay} / {press} ms",
    "Taratura…": "Calibrate…",
    "Taratura": "Calibration",
    "taratura in corso…": "calibrating…",
    "Trova i tempi più rapidi con cui VirtualDJ riceve tutti i comandi su questo PC":
        "Finds the fastest timings at which VirtualDJ still receives every command on this PC",
    "Acceso: tema scuro · spento: tema chiaro": "On: dark theme · off: light theme",
    "Acceso: BrainDJ resta sopra a VirtualDJ e alle altre finestre": "On: BrainDJ stays above VirtualDJ and other windows",
    "Tema scuro": "Dark theme",
    "Sempre in primo piano": "Always on top",
    "Transizione predefinita": "Default transition",
    "Preview: riparti prima della transizione di": "Preview: restart before the transition by",
    "Preview: chiedi conferma se un brano suona": "Preview: ask first if a song is playing",
    "Acceso: se un brano sta suonando, BrainDJ chiede conferma prima di avviare la preview · spento: la preview parte "
    "subito e lo interrompe":
        "On: if a song is playing, BrainDJ asks before it starts the preview · off: the preview starts at once and "
        "interrupts it",
    "Velocità dei comandi": "Command speed",
    "Ripristina disposizione": "Reset layout",
    "Riporta le card e le colonne della scaletta alle dimensioni iniziali":
        "Puts the cards and the setlist columns back to their initial sizes",
    "Espandi": "Expand",
    "Riduci": "Collapse",
    "Disposizione delle card": "Card layout",
    "Esporta…": "Export…",
    "Importa…": "Import…",
    "Esporta": "Export",
    "Importa": "Import",
    "Salva in un file scaletta, transizioni, profili e impostazioni":
        "Saves setlist, transitions, profiles and settings to a file",
    "Sostituisce scaletta, transizioni, profili e impostazioni con quelli di un file esportato":
        "Replaces setlist, transitions, profiles and settings with those of an exported file",
    "Configurazione guidata…": "Setup guide…",
    "Configurazione guidata": "Setup guide",
    "Prepara VirtualDJ per BrainDJ passo per passo e importa la scaletta":
        "Prepares VirtualDJ for BrainDJ step by step and imports the setlist",
    "Configurazione di VirtualDJ": "VirtualDJ setup",
    "Controlla aggiornamenti": "Check for updates",
    "Cerca una versione più recente di BrainDJ su GitHub e la installa":
        "Looks for a newer BrainDJ on GitHub and installs it",
    "Versione": "Version",
    "Lingua": "Language",
    "Lingua del sistema": "System language",
    "Lingua del sistema: italiano se Windows è in italiano, altrimenti inglese":
        "System language: Italian if Windows is in Italian, English otherwise",
    "Riavvio BrainDJ ora per cambiare lingua?": "Restart BrainDJ now to change the language?",
    "Controllo…": "Checking…",
    "Aggiornamenti": "Updates",
    "Non riesco a controllare gli aggiornamenti su GitHub:\n{error}": "Could not check for updates on GitHub:\n{error}",
    "Hai già l'ultima versione ({version}).": "You already have the latest version ({version}).",
    "È uscita la versione {tag}. Stai usando BrainDJ dai sorgenti: aggiornalo con git pull.":
        "Version {tag} is out. You are running BrainDJ from source: update it with git pull.",
    "La versione {tag} non contiene ancora il programma: riprova più tardi.":
        "Version {tag} does not contain the program yet: try again later.",
    "È disponibile la versione {tag} (hai la {version}). La scarico e riavvio BrainDJ? Scaletta, transizioni e "
    "impostazioni restano. BrainDJ riparte in modalità manuale.":
        "Version {tag} is available (you have {version}). Download it and restart BrainDJ? Setlist, transitions and "
        "settings are kept. BrainDJ restarts in Manual mode.",
    "Aggiornamento a {tag}": "Updating to {tag}",
    "Download": "Download",
    "Installazione": "Installation",
    "Download: {done} di {total} MB": "Download: {done} of {total} MB",
    "Download: {done} MB": "Download: {done} MB",
    "Aggiornamento non riuscito, resta la versione attuale:\n{error}": "Update failed, the current version stays:\n{error}",
    "il file scaricato non è un programma Windows": "the downloaded file is not a Windows program",
    "download incompleto ({done} di {total} byte)": "incomplete download ({done} of {total} bytes)",
    "Tutti i file": "All files",
    "Non riesco a scrivere il file:\n{error}": "Could not write the file:\n{error}",
    "Fatto: scaletta, transizioni, profili e impostazioni salvati.": "Done: setlist, transitions, profiles and settings saved.",
    "Il file non è un backup valido di BrainDJ: non ho cambiato niente.":
        "The file is not a valid BrainDJ backup: nothing was changed.",
    "Sostituisco scaletta e transizioni ({n} brani), profili e impostazioni con quelli del file? Quelli attuali "
    "andranno persi (esportali prima, se ti servono). La velocità dei comandi resta quella tarata su questo PC."
    "\n\nBrainDJ si riavvia in modalità manuale.":
        "Replace setlist and transitions ({n} songs), profiles and settings with those in the file? The current ones "
        "will be lost (export them first if you need them). The command speed stays the one calibrated on this PC."
        "\n\nBrainDJ restarts in Manual mode.",
    "BrainDJ prova diverse velocità e controlla con la telemetria che VirtualDJ riceva ogni comando. Durante la prova "
    "(fino a un paio di minuti) muove il crossfader e la posizione dei due deck in pausa; alla fine il crossfader "
    "torna al centro e i deck all'inizio.\n\nProcedo?":
        "BrainDJ tries several speeds and checks through telemetry that VirtualDJ receives every command. During the "
        "test (up to a couple of minutes) it moves the crossfader and the position of the two paused decks; at the end "
        "the crossfader goes back to the center and the decks to the start.\n\nGo ahead?",
    "Fatto: ritardi tasti {delay} / {press} ms, salvati per questo PC.":
        "Done: key delays {delay} / {press} ms, saved for this PC.",
    "Nessuna velocità ha passato tutte le prove: restano i tempi di prima. Controlla che VirtualDJ abbia le shortcut "
    "di BrainDJ e riprova.":
        "No speed passed every check: the previous timings stay. Check that VirtualDJ has BrainDJ's shortcuts and "
        "try again.",
    # search
    "Aggiungi brano": "Add song",
    "+ Aggiungi brano": "+ Add song",
    "Cerca nella libreria di VirtualDJ e aggiunge i brani scelti in fondo alla scaletta":
        "Searches VirtualDJ's library and adds the chosen songs at the end of the setlist",
    "Spunta i brani da aggiungere in fondo alla scaletta": "Tick the songs to add at the end of the setlist",
    "Aggiungi ({n})": "Add ({n})",
    "Annulla": "Cancel",
    "Cerca titolo, artista o file…": "Search title, artist or file…",
    "{hits} brani (max 50) su {total}": "{hits} songs (max 50) of {total}",
    "Scrivi per cercare fra {total} brani": "Type to search {total} songs",
    "VirtualDJ cerca anche nei cataloghi online, quindi può caricare la versione in streaming invece di quella "
    "locale. In VirtualDJ: Impostazioni → Opzioni, cerca {names} e metti «no».":
        "VirtualDJ also searches the online catalogs, so it may load the streaming version instead of your local "
        "file. In VirtualDJ: Settings → Options, find {names} and set it to “no”.",
    # setlist
    "#": "#",
    "Titolo": "Title",
    "Artista": "Artist",
    "Durata": "Length",
    "BPM": "BPM",
    "Mix": "Mix",
    "▶  Avvia playlist": "▶  Start playlist",
    "▶  Riproduci playlist da qui": "▶  Play playlist from here",
    "Passa in automatico e fa partire la scaletta dal primo brano non ancora suonato (se un brano è in onda, "
    "quello arriva subito dopo, mixato)":
        "Switches to Automatic and starts the setlist from the first song not played yet (with a song on air, "
        "that one comes right after it, mixed in)",
    "Importa playlist…": "Import playlist…",
    "Aggiunge in fondo alla scaletta le canzoni di un file .txt (una per riga, es. «Artista - Titolo»)":
        "Appends the songs of a .txt file to the setlist (one per line, e.g. “Artist - Title”)",
    "Svuota": "Clear",
    "Aspetto": "Appearance",
    "Importa da file": "Import from file",
    "Transizioni": "Transitions",
    "Backup e versione": "Backup and version",
    "Toglie tutti i brani dalla scaletta (chiede conferma)": "Removes every song from the setlist (asks first)",
    "Scaletta": "Setlist",
    "Cerca nella scaletta…": "Search the setlist…",
    "Mostra solo i brani con tutte le parole nel titolo, nell'artista o nel nome del file":
        "Shows only the songs with every word in the title, artist or file name",
    "Personalizzata": "Custom",
    "(non trovato) {path}": "(not found) {path}",
    "In onda: non si può togliere": "On air: cannot be removed",
    "Rimuovi dalla scaletta": "Remove from the setlist",
    # transition editor
    "{deck} · uscente": "{deck} · outgoing",
    "{deck} · entrante": "{deck} · incoming",
    "verso {deck}": "to {deck}",
    "al centro": "center",
    "con sync": "with sync",
    "senza sync": "without sync",
    "solo voce": "vocals only",
    "strumentale": "instrumental",
    "ripristina": "reset",
    "BrakeStart (fa partire il deck)": "BrakeStart (starts the deck)",
    "esci": "exit",
    "originale": "original",
    "al valore": "to value",
    "∥ insieme": "∥ together",
    "Parte insieme al blocco sopra invece che dopo (es. crossfader e filtro nello stesso momento)":
        "Starts together with the block above instead of after it (e.g. crossfader and filter at the same time)",
    "dopo": "after",
    "in": "over",
    "Aspetta, poi agisce di colpo": "Waits, then acts at once",
    "Si sposta gradualmente durante questo tempo": "Moves gradually over this time",
    "Togli il blocco": "Remove the block",
    "0 = nessuna modifica · verso − più bassi · verso + più alti": "0 = no change · toward − more bass · toward + more treble",
    "0 = normale · verso − più melodia (−50 = solo melodia) · verso + più voce (+50 = solo voce)":
        "0 = normal · toward − more melody (−50 = melody only) · toward + more vocals (+50 = vocals only)",
    "Anticipa (−) o ritarda (+) la partenza rispetto al cue": "Starts earlier (−) or later (+) than the cue",
    "Aggiungi": "Add",
    "Prova questa transizione: il brano riparte qualche secondo prima (vedi Impostazioni), la transizione suona e "
    "dopo 3 s ricomincia (il brano entrante torna al suo punto di partenza). Spegni per proseguire; a transizione in "
    "corso la interrompe subito e passa in manuale (Automix OFF).":
        "Try this transition: the song restarts a few seconds earlier (see Settings), the transition plays and "
        "after 3 s it starts over (the incoming song goes back to its start point). Turn it off to move on; during the "
        "transition this stops it at once and switches to Manual (Automix OFF).",
    "■  Ferma preview": "■  Stop preview",
    "La transizione inizia a:": "The transition starts at:",
    "Il prossimo brano parte a:": "The next song starts at:",
    "Punto da cui parte il prossimo brano quando entra nel mix": "Where the next song starts when it enters the mix",
    "Nessun brano": "No song",
    "«{title}» è l'ultimo brano: nessuna transizione": "“{title}” is the last song: no transition",
    "Cue di fine (auto, {time})": "End cue (auto, {time})",
    "Fine brano (auto)": "Song end (auto)",
    "Fine brano ({time})": "Song end ({time})",
    "Cue di inizio (auto, {time})": "Start cue (auto, {time})",
    "Cue {num} (rimossa in VirtualDJ)": "Cue {num} (removed in VirtualDJ)",
    "Inizio brano (auto)": "Song start (auto)",
    "Inizio brano (0:00)": "Song start (0:00)",
    "Nuovo profilo…": "New profile…",
    "Salva i blocchi di questa transizione come nuovo profilo": "Saves this transition's blocks as a new profile",
    "Durata {time} ({seconds:.1f} s)": "Length {time} ({seconds:.1f} s)",
    "Punto di questo brano in cui inizia il mix": "Point of this song where the mix starts",
    "I BPM dei due brani ({bpm_out:.0f} → {bpm_in:.0f}) differiscono più del {limit:.0f}%: il sync "
    "può portare il brano entrante a un multiplo del tempo (es. doppio). Valuta un mix senza sync.":
        "The two songs' BPMs ({bpm_out:.0f} → {bpm_in:.0f}) differ by more than {limit:.0f}%: sync "
        "may take the incoming song to a multiple of the tempo (e.g. double). Consider a mix without sync.",
    "Nessun blocco avvia il brano entrante: aggiungi «Avvia entrante», o partirà solo a mix finito.":
        "No block starts the incoming song: add «Start incoming», or it will start only when the mix is over.",
    "Un brano sta suonando: la preview lo interrompe per provare questa transizione. Continuo?":
        "A song is playing: the preview interrupts it to try this transition. Go on?",
    "Avvia preview": "Start preview",
    "Salva come profilo": "Save as profile",
    "Nome del profilo:": "Profile name:",
    # setup wizard
    "Indietro": "Back",
    "Avanti": "Next",
    "Fine": "Finish",
    "Chiudi": "Close",
    "Benvenuto in BrainDJ": "Welcome to BrainDJ",
    "BrainDJ suona la tua scaletta in VirtualDJ e fa le transizioni da solo, premendo per te le scorciatoie da "
    "tastiera di VirtualDJ. Ti avvisa e reagisce se intervieni a mano.<br><br>Questa guida prepara VirtualDJ in "
    "pochi passi: la libreria, la mappatura della tastiera, cinque opzioni e la scaletta. Ogni passo si controlla "
    "da solo e diventa verde quando è a posto. Puoi riaprirla quando vuoi da ⚙ Impostazioni.":
        "BrainDJ plays your setlist in VirtualDJ and mixes the transitions by itself, pressing VirtualDJ's keyboard "
        "shortcuts for you. It warns you and follows along when you step in by hand.<br><br>This guide prepares "
        "VirtualDJ in a few steps: the library, the keyboard mapping, five options and the setlist. Each step checks "
        "itself and turns green when it is done. You can reopen it any time from ⚙ Settings.",
    "1 · VirtualDJ e la tua musica": "1 · VirtualDJ and your music",
    "Installa <a href='https://www.virtualdj.com/download/'>VirtualDJ</a> (va bene la versione gratuita), aprilo "
    "una volta e aggiungi le cartelle con la tua musica. BrainDJ legge i brani, le cue e i BPM dalla libreria di "
    "VirtualDJ (senza modificarla).":
        "Install <a href='https://www.virtualdj.com/download/'>VirtualDJ</a> (the free version is fine), open it "
        "once and add the folders with your music. BrainDJ reads songs, cues and BPM from VirtualDJ's library "
        "(without changing it).",
    "2 · Mappatura della tastiera": "2 · Keyboard mapping",
    "BrainDJ comanda VirtualDJ con le sue scorciatoie (<code>CTRL+SHIFT+…</code>): servono nella mappatura "
    "<b>BrainDJ</b>, che sostituisce quella da tastiera predefinita.<br><br>1. <b>Chiudi VirtualDJ</b>.<br>"
    "2. Premi <b>Installa mappatura</b>.<br>3. Apri VirtualDJ → Impostazioni → Controller → <b>KEYBOARD</b> e "
    "scegli la mappatura <b>BrainDJ</b>.":
        "BrainDJ drives VirtualDJ with its own shortcuts (<code>CTRL+SHIFT+…</code>): they live in the "
        "<b>BrainDJ</b> mapping, which replaces the default keyboard one.<br><br>1. <b>Close VirtualDJ</b>.<br>"
        "2. Press <b>Install mapping</b>.<br>3. Open VirtualDJ → Settings → Controllers → <b>KEYBOARD</b> and "
        "pick the <b>BrainDJ</b> mapping.",
    "Installa mappatura": "Install mapping",
    "Mappatura di VirtualDJ da aggiornare": "VirtualDJ mapping needs an update",
    "Questa versione di BrainDJ usa una nuova mappatura della tastiera di VirtualDJ, ma in VirtualDJ c'è ancora "
    "quella vecchia.\n\nFinché non la aggiorni, alcuni comandi possono non arrivare o fare la cosa sbagliata e le "
    "nuove funzioni di BrainDJ non funzionano.\n\nChiudi VirtualDJ, premi «Aggiorna mappatura» e poi riapri "
    "VirtualDJ: la mappatura BrainDJ resta quella scelta, non serve selezionarla di nuovo.":
        "This version of BrainDJ uses a new VirtualDJ keyboard mapping, but VirtualDJ still has the old one.\n\n"
        "Until you update it, some commands may not arrive or may do the wrong thing, and BrainDJ's new features "
        "do not work.\n\nClose VirtualDJ, press “Update mapping”, then open VirtualDJ again: the BrainDJ mapping stays "
        "selected, no need to choose it again.",
    "Aggiorna mappatura": "Update mapping",
    "Più tardi": "Later",
    "Mappatura aggiornata: apri VirtualDJ per usarla.": "Mapping updated: open VirtualDJ to use it.",
    "3 · Opzioni di VirtualDJ": "3 · VirtualDJ options",
    "In VirtualDJ → Impostazioni → <b>Opzioni</b>, cerca ognuna di queste opzioni e impostala così:{table}Le prime "
    "due mandano a BrainDJ lo stato dei deck, le altre fanno trovare alla ricerca i tuoi file invece dei brani in "
    "streaming, l'ultima evita che un file video apra la finestra video a schermo intero. VirtualDJ salva le opzioni quando lo <b>chiudi</b>: il controllo qui sotto si aggiorna dopo.":
        "In VirtualDJ → Settings → <b>Options</b>, find each of these options and set it like this:{table}The first "
        "two send the decks' state to BrainDJ, the others make the search find your files instead of streaming "
        "tracks, the last one keeps a video file from opening the full-screen video window. VirtualDJ saves its options when you <b>close</b> it: the check below updates after that.",
    "4 · AutoHotkey": "4 · AutoHotkey",
    "BrainDJ preme i tasti in VirtualDJ con AutoHotkey v2, anche quando VirtualDJ non è in primo piano. La versione "
    ".exe di BrainDJ lo contiene già; se lo avvii dai sorgenti installa <a href='https://www.autohotkey.com/'>"
    "AutoHotkey v2</a> nella cartella predefinita.":
        "BrainDJ presses keys in VirtualDJ with AutoHotkey v2, even when VirtualDJ is in the background. The .exe "
        "version of BrainDJ already contains it; if you run it from source, install "
        "<a href='https://www.autohotkey.com/'>AutoHotkey v2</a> in its default folder.",
    "5 · La scaletta": "5 · The setlist",
    "Puoi aggiungere i brani con il pulsante <b>+ Aggiungi brano</b> oppure importarli da un file di testo: un brano per riga, "
    "come <code>Artista - Titolo</code> (o il percorso del file). Le righe vuote e quelle che iniziano con "
    "<code>#</code> vengono saltate; BrainDJ ti dice quali righe non ha trovato nella libreria. A ogni brano BrainDJ "
    "dà la transizione predefinita, che poi puoi cambiare.":
        "You can add songs with the <b>+ Add song</b> button or import them from a text file: one song per line, like "
        "<code>Artist - Title</code> (or the file path). Empty lines and lines starting with <code>#</code> are "
        "skipped; BrainDJ tells you which lines it did not find in the library. Each song gets the default "
        "transition, which you can change later.",
    "Importa playlist (.txt)…": "Import playlist (.txt)…",
    "Fatto": "Done",
    "Apri VirtualDJ: in alto a sinistra in BrainDJ il badge diventa <b>VirtualDJ connesso</b> entro pochi secondi. "
    "BrainDJ parte sempre in modalità manuale: accendi <b>Automix</b> o premi play sulla scaletta per farlo "
    "suonare.<br><br>Consigliato su un PC nuovo: carica un brano su entrambi i deck, mettili in pausa e lancia "
    "⚙ Impostazioni → Velocità dei comandi → <b>Taratura…</b>, che trova i tempi più rapidi che VirtualDJ riceve "
    "su questo PC.":
        "Open VirtualDJ: within a few seconds the badge at the top left of BrainDJ turns <b>VirtualDJ connected</b>. "
        "BrainDJ always starts in Manual mode: turn on <b>Automix</b> or press play on the setlist to let it play."
        "<br><br>Recommended on a new PC: load a song on both decks, pause them and run ⚙ Settings → Command speed → "
        "<b>Calibrate…</b>, which finds the fastest timings VirtualDJ receives on this PC.",
    "Libreria di VirtualDJ trovata: {n} brani.": "VirtualDJ library found: {n} songs.",
    "La libreria di VirtualDJ è vuota: aggiungi la tua musica in VirtualDJ.":
        "VirtualDJ's library is empty: add your music in VirtualDJ.",
    "VirtualDJ non trovato: installalo, aprilo una volta e aggiungi la tua musica.":
        "VirtualDJ not found: install it, open it once and add your music.",
    "Mappatura non installata.": "Mapping not installed.",
    "Mappatura di una versione precedente di BrainDJ: reinstallala.": "Mapping from an older BrainDJ: install it again.",
    "Mappatura installata. Ricordati di sceglierla in VirtualDJ (Controller → KEYBOARD).":
        "Mapping installed. Remember to pick it in VirtualDJ (Controllers → KEYBOARD).",
    "Impostazioni di VirtualDJ non trovate: apri e chiudi VirtualDJ una volta.":
        "VirtualDJ settings not found: open and close VirtualDJ once.",
    "{option} (ora: {value})": "{option} (now: {value})",
    "predefinito": "default",
    "Da cambiare: {options}": "To change: {options}",
    "Tutte e cinque le opzioni sono a posto.": "All five options are set.",
    "AutoHotkey pronto.": "AutoHotkey ready.",
    "AutoHotkey non trovato in {folder}.": "AutoHotkey not found in {folder}.",
    "In scaletta: {n} brani.": "In the setlist: {n} songs.",
    "La scaletta è vuota.": "The setlist is empty.",
    "VirtualDJ connesso: è tutto pronto.": "VirtualDJ connected: everything is ready.",
    "VirtualDJ non connesso: aprilo e controlla i passi 2 e 3.": "VirtualDJ not connected: open it and check steps 2 and 3.",
    "VirtualDJ legge le mappature quando si apre: è chiuso?": "VirtualDJ reads mappings when it starts: is it closed?",
    "Esiste già un file «{name}»: lo sostituisco con quello di questa versione?":
        "A file “{name}” already exists: replace it with this version's?",
    "Non riesco a scrivere in {folder}:\n{error}": "Could not write to {folder}:\n{error}",
    "Attendi": "Wait",
    "Attendi {seconds:g} s": "Wait {seconds:g} s",
    "●  Registra": "●  Record",
    "■  Stop": "■  Stop",
    "Registra mix": "Record mix",
    "Registra un mix fatto a mano in VirtualDJ (modalità manuale): premi, mixa i due brani, poi premi Stop. "
    "BrainDJ propone le tue mosse come blocchi di questa transizione.":
        "Record a mix you make by hand in VirtualDJ (Manual mode): press, mix the two songs, then press Stop. "
        "BrainDJ offers your moves as the blocks of this transition.",
    "Fai partire il brano uscente, poi premi Registra.": "Start the outgoing song, then press Record.",
    "Il brano uscente non è in scaletta: aggiungilo e registra di nuovo.":
        "The outgoing song is not in the setlist: add it and record again.",
    "Il brano entrante non è il successivo in scaletta.": "The incoming song is not the next one in the setlist.",
    "Nessuna azione registrata.": "Nothing was recorded.",
    "Mix registrato da «{out}»: {n} blocchi, {seconds:.1f} s.\n\nLo uso come transizione di «{out}»? "
    "Quella attuale viene sostituita; poi puoi ritoccarla qui.":
        "Mix recorded from “{out}”: {n} blocks, {seconds:.1f} s.\n\nUse it as the transition of “{out}”? "
        "It replaces the current one; you can fine-tune it here afterwards.",
    "Posizione del brano uscente sconosciuta: la transizione parte dal punto automatico.":
        "Position of the outgoing song unknown: the transition starts at the automatic point.",
    "Il brano entrante non è partito durante la registrazione: aggiungi il blocco «Avvia entrante».":
        "The incoming song did not start during the recording: add the “Start incoming” block.",
    "Brano entrante non riconosciuto: parte dal suo punto automatico.":
        "Incoming song not recognized: it starts from its automatic point.",
    "Il brano entrante è partito da {time:.1f} s, lontano dalle sue cue: parte dalla più vicina.":
        "The incoming song started at {time:.1f} s, far from its cues: it starts from the nearest one.",
    "Loop di {beats:g} battiti sul deck {deck}: diventa {size}.": "{beats:g}-beat loop on deck {deck}: becomes {size}.",
    "Stem del deck {deck} (voce {v:.0f}%, melodia {i:.0f}%, bassi {b:.0f}%): uso il preset più vicino.":
        "Stems of deck {deck} (vocal {v:.0f}%, melody {i:.0f}%, bass {b:.0f}%): using the nearest preset.",
    "Segna i brani riprodotti": "Mark played songs",
    "Acceso: i brani della scaletta già andati in onda si scuriscono e vengono saltati "
    "(fino al riavvio di BrainDJ) · spento: nessun brano viene segnato":
        "On: setlist songs that already went on air are darkened and skipped (until BrainDJ restarts) "
        "· off: no song is marked",
    "Clic: usa questo profilo · tasto destro: rinomina o elimina": "Click: use this profile · right click: rename or delete",
    "Transizione personalizzata di questo brano · tasto destro: rinomina o elimina":
        "This song's custom transition · right click: rename or delete",
    "Rinomina…": "Rename…",
    "Rinomina profilo": "Rename profile",
    "Elimina": "Delete",
    "Elimino il profilo «{name}»? I brani che lo usano passano al profilo predefinito; le loro transizioni "
    "personalizzate restano.":
        "Delete the profile “{name}”? The songs that use it switch to the default profile; their custom transitions stay.",
    "Rinomina transizione": "Rename transition",
    "Nome della transizione:": "Transition name:",
    "Elimino la transizione personalizzata «{name}» di questo brano?": "Delete this song's custom transition “{name}”?",
    "Salva nel profilo": "Save to the profile",
    "Salva": "Save",
    "Salva le modifiche nel profilo: valgono per tutti i brani che lo usano":
        "Saves the changes into the profile: they apply to every song that uses it",
    "Salva le modifiche nella transizione personalizzata di questo brano":
        "Saves the changes into this song's custom transition",
    "Salva solo per questo brano": "Save only for this song",
    "Salva queste modifiche come transizione personalizzata di questo brano: il profilo non cambia":
        "Saves these changes as this song's custom transition: the profile does not change",
    "Questo brano ha già la transizione personalizzata «{name}»: la sostituisco con queste modifiche?":
        "This song already has the custom transition “{name}”: replace it with these changes?",
    "Modifiche non salvate": "Unsaved changes",
    "Hai modificato «{name}» senza salvare. Vuoi annullare le modifiche?\n\n"
    "Per tenerle, premi «Continua a modificare» e poi «Salva nel profilo» (vale per tutti i brani che lo usano) "
    "o «Salva solo per questo brano».":
        "You changed “{name}” without saving. Do you want to discard the changes?\n\n"
        "To keep them, press “Keep editing”, then “Save to the profile” (it applies to every song that uses it) "
        "or “Save only for this song”.",
    "Hai modificato «{name}» senza salvare. Vuoi annullare le modifiche?\n\n"
    "Per tenerle, premi «Continua a modificare» e poi «Salva».":
        "You changed “{name}” without saving. Do you want to discard the changes?\n\n"
        "To keep them, press “Keep editing”, then “Save”.",
    "Annulla modifiche": "Discard changes",
    "Scarta le modifiche non salvate e torna alla versione salvata":
        "Drops the unsaved changes and goes back to the saved version",
    "Continua a modificare": "Keep editing",
    "Rimuovi brano": "Remove song",
    "Tolgo «{title}» dalla scaletta? La sua transizione andrà persa.":
        "Remove “{title}” from the setlist? Its transition will be lost.",
    "Rimuovi": "Remove",
    "Errore interno di BrainDJ: i dettagli sono in braindj.log": "BrainDJ internal error: the details are in braindj.log",
    "«{title}»: cue di uscita {num}": "“{title}”: exit cue {num}",
    "«{title}»: cue d'ingresso {num}": "“{title}”: start cue {num}",
    "… e altri {n}": "… and {n} more",
    "Ricollegati ai file di questo PC ({n}):": "Linked to this PC's files ({n}):",
    "Non trovati nella libreria di VirtualDJ ({n}):": "Not found in VirtualDJ's library ({n}):",
    "File che non esistono su questo PC ({n}):": "Files that do not exist on this PC ({n}):",
    "Cue usate dalle transizioni che in VirtualDJ non esistono ({n}): l'uscita parte all'orario salvato, "
    "l'ingresso dal punto automatico.":
        "Cues used by transitions that do not exist in VirtualDJ ({n}): the exit starts at the saved time, "
        "the incoming song from its automatic point.",
    "Controllo della scaletta": "Setlist check",
    # startup
    "BrainDJ è già aperto: usa la finestra che c'è già.": "BrainDJ is already open: use the window that is there.",
    "La porta {port} è occupata da un altro programma: BrainDJ non riceve lo stato di VirtualDJ e non può "
    "mixare. Chiudi quel programma e riapri BrainDJ.":
        "Port {port} is taken by another program: BrainDJ does not receive VirtualDJ's state and cannot mix. "
        "Close that program and open BrainDJ again.",
    "File danneggiato": "Damaged file",
    "Non riesco a leggere questi file, li ho messi da parte senza cancellarli:\n{files}\n\n"
    "Le copie dei giorni precedenti sono in {folder}.":
        "I cannot read these files, so I set them aside without deleting them:\n{files}\n\n"
        "The copies of the previous days are in {folder}.",
}
