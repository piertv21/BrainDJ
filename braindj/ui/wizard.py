"""Setup guide: takes a clean VirtualDJ install to a working BrainDJ, one step per page.

Each page shows a live check (refreshed every second), so the user sees a step turn green as soon as it is done.
"""
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWizard, QWizardPage

from braindj import config, library
from braindj.i18n import tr
from braindj.ui import theme
from braindj.vdj.shortcuts import MAPPER_NAME, render_mapper


class Step(QWizardPage):
    def __init__(self, title: str, text: str, check=None, buttons=()):
        """check() -> (ok, status text); buttons: (label, slot) pairs."""
        super().__init__()
        self.setTitle(title)
        self._check = check
        lay = QVBoxLayout(self)
        body = QLabel(text, wordWrap=True, openExternalLinks=True, textFormat=Qt.RichText)
        lay.addWidget(body)
        if buttons:
            row = QHBoxLayout()
            for label, slot in buttons:
                b = QPushButton(label)
                b.clicked.connect(slot)
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
        self.status = QLabel(wordWrap=True)
        lay.addWidget(self.status)
        self.status.setVisible(check is not None)  # after addWidget, or it flashes as its own window
        lay.addStretch()

    def refresh(self) -> None:
        if self._check:
            ok, text = self._check()
            theme.set_badge(self.status, ("✓ " if ok else "✗ ") + text, "ok" if ok else "bad")


class SetupWizard(QWizard):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.ctl = window, window.ctl
        self.setWindowTitle(tr("Configurazione guidata"))
        self.setWizardStyle(QWizard.ClassicStyle)  # the other styles paint the page white, unreadable in the dark theme
        self.setMinimumSize(640, 460)
        for button, text in ((QWizard.BackButton, tr("Indietro")), (QWizard.NextButton, tr("Avanti")),
                             (QWizard.FinishButton, tr("Fine")), (QWizard.CancelButton, tr("Chiudi"))):
            self.setButtonText(button, text)
        opts = "".join(f"<tr><td><code>{k}</code></td><td>&nbsp;&nbsp;<b>{v}</b></td></tr>"
                       for k, v in library.VDJ_OPTIONS.items())
        for page in (
            Step(tr("Benvenuto in BrainDJ"),
                 tr("BrainDJ suona la tua scaletta in VirtualDJ e fa le transizioni da solo, premendo per te le "
                 "scorciatoie da tastiera di VirtualDJ. Ti avvisa e reagisce se intervieni a mano.<br><br>"
                 "Questa guida prepara VirtualDJ in pochi passi: la libreria, la mappatura della tastiera, "
                 "sei opzioni e la scaletta. Ogni passo si controlla da solo e diventa verde quando è a posto. "
                 "Puoi riaprirla quando vuoi da ⚙ Impostazioni.")),
            Step(tr("1 · VirtualDJ e la tua musica"),
                 tr("Installa <a href='https://www.virtualdj.com/download/'>VirtualDJ</a> (va bene la versione "
                 "gratuita), aprilo una volta e aggiungi le cartelle con la tua musica. BrainDJ legge i brani, le cue "
                 "e i BPM dalla libreria di VirtualDJ (senza modificarla)."),
                 self._check_library),
            Step(tr("2 · Mappatura della tastiera"),
                 tr("BrainDJ comanda VirtualDJ con le sue scorciatoie (<code>CTRL+SHIFT+…</code>): servono nella "
                 "mappatura <b>BrainDJ</b>, che sostituisce quella da tastiera predefinita.<br><br>"
                 "1. <b>Chiudi VirtualDJ</b>.<br>2. Premi <b>Installa mappatura</b>.<br>"
                 "3. Apri VirtualDJ → Impostazioni → Controller → <b>KEYBOARD</b> e scegli la mappatura "
                 "<b>BrainDJ</b>."),
                 self._check_mapper, [(tr("Installa mappatura"), self._install_mapper)]),
            Step(tr("3 · Opzioni di VirtualDJ"),
                 tr("In VirtualDJ → Impostazioni → <b>Opzioni</b>, cerca ognuna di queste opzioni e impostala così:"
                    "{table}"
                    "Le prime due mandano a BrainDJ lo stato dei deck, le due dopo fanno trovare alla ricerca i tuoi "
                    "file invece dei brani in streaming, la quinta evita che un file video apra la finestra video a "
                    "schermo intero, l'ultima fa partire i loop a tempo. VirtualDJ salva le opzioni quando lo <b>chiudi</b>: "
                    "il controllo qui sotto si aggiorna dopo.", table=f"<table style='margin:8px 0'>{opts}</table>"),
                 self._check_options),
            Step(tr("4 · AutoHotkey"),
                 tr("BrainDJ preme i tasti in VirtualDJ con AutoHotkey v2, anche quando VirtualDJ non è in primo piano. "
                 "La versione .exe di BrainDJ lo contiene già; se lo avvii dai sorgenti installa "
                 "<a href='https://www.autohotkey.com/'>AutoHotkey v2</a> nella cartella predefinita."),
                 self._check_ahk),
            Step(tr("5 · La scaletta"),
                 tr("Puoi aggiungere i brani con il pulsante <b>+ Aggiungi brano</b> oppure importarli da un file di testo: "
                 "un brano per riga, come <code>Artista - Titolo</code> (o il percorso del file). Le righe vuote e "
                 "quelle che iniziano con <code>#</code> vengono saltate; BrainDJ ti dice quali righe non ha "
                 "trovato nella libreria. A ogni brano BrainDJ dà la transizione predefinita, che poi puoi "
                 "cambiare."),
                 self._check_setlist, [(tr("Importa playlist (.txt)…"), self.win._import_playlist)]),
            Step(tr("Fatto"),
                 tr("Apri VirtualDJ: in alto a sinistra in BrainDJ il badge diventa <b>VirtualDJ connesso</b> entro "
                 "pochi secondi. BrainDJ parte sempre in modalità manuale: accendi <b>Automix</b> o premi play "
                 "sulla scaletta per farlo suonare.<br><br>"
                 "Consigliato su un PC nuovo: carica un brano su entrambi i deck, mettili in pausa e lancia "
                 "⚙ Impostazioni → Velocità dei comandi → <b>Taratura…</b>, che trova i tempi più rapidi che "
                 "VirtualDJ riceve su questo PC."),
                 self._check_connected),
        ):
            self.addPage(page)
        self.currentIdChanged.connect(self._refresh)
        self._timer = QTimer(self, interval=1000, timeout=self._refresh)
        self._timer.start()

    def _refresh(self, *_) -> None:
        if self.currentPage():
            self.currentPage().refresh()

    # ---- checks: (ok, text) ----
    def _check_library(self):
        n = len(self.ctl.engine.library)
        if n:
            return True, tr("Libreria di VirtualDJ trovata: {n} brani.", n=n)
        if config.VDJ_DATABASE.exists():
            return False, tr("La libreria di VirtualDJ è vuota: aggiungi la tua musica in VirtualDJ.")
        return False, tr("VirtualDJ non trovato: installalo, aprilo una volta e aggiungi la tua musica.")

    def _check_mapper(self):
        try:
            current = (config.VDJ_MAPPERS / MAPPER_NAME).read_bytes()
        except OSError:
            return False, tr("Mappatura non installata.")
        if current != render_mapper().encode("utf-8"):
            return False, tr("Mappatura di una versione precedente di BrainDJ: reinstallala.")
        return True, tr("Mappatura installata. Ricordati di sceglierla in VirtualDJ (Controller → KEYBOARD).")

    def _check_options(self):
        if not config.VDJ_SETTINGS.exists():
            return False, tr("Impostazioni di VirtualDJ non trovate: apri e chiudi VirtualDJ una volta.")
        values = library.vdj_option_values(config.VDJ_SETTINGS)
        wrong = [tr("{option} (ora: {value})", option=k, value=v or tr("predefinito")) for k, v in values.items()
                 if (v or "").lower() != library.VDJ_OPTIONS[k].lower()]
        if wrong:
            return False, tr("Da cambiare: {options}", options=", ".join(wrong))
        return True, tr("Tutte e sei le opzioni sono a posto.")

    def _check_ahk(self):
        if config.AHK_EXE.exists():
            return True, tr("AutoHotkey pronto.")
        return False, tr("AutoHotkey non trovato in {folder}.", folder=config.AHK_EXE.parent)

    def _check_setlist(self):
        n = len(self.ctl.session.setlist)
        return (True, tr("In scaletta: {n} brani.", n=n)) if n else (False, tr("La scaletta è vuota."))

    def _check_connected(self):
        if self.ctl.vdj_alive(time.monotonic()):
            return True, tr("VirtualDJ connesso: è tutto pronto.")
        return False, tr("VirtualDJ non connesso: aprilo e controlla i passi 2 e 3.")

    # ---- actions ----
    def _install_mapper(self) -> None:
        dest = config.VDJ_MAPPERS / MAPPER_NAME
        if dest.exists() and dest.read_bytes() != render_mapper().encode("utf-8") and QMessageBox.question(
                self, tr("Installa mappatura"),
                tr("Esiste già un file «{name}»: lo sostituisco con quello di questa versione?", name=MAPPER_NAME),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        install_mapper(self)
        self._refresh()


def install_mapper(parent) -> bool:
    """Write this version's keyboard mapper into VirtualDJ's Mappers folder, once VirtualDJ is closed."""
    title = tr("Installa mappatura")
    if QMessageBox.question(parent, title, tr("VirtualDJ legge le mappature quando si apre: è chiuso?"),
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
        return False
    dest = config.VDJ_MAPPERS / MAPPER_NAME
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_bytes(render_mapper().encode("utf-8"))  # CRLF like VirtualDJ's own mappers, no BOM
        os.replace(tmp, dest)
    except OSError as e:
        QMessageBox.warning(parent, title, tr("Non riesco a scrivere in {folder}:\n{error}", folder=dest.parent, error=e))
        return False
    return True


def offer_mapper_update(parent) -> None:
    """After an update that changed the mapper: explain why it matters and install it, instead of the whole guide."""
    box = QMessageBox(QMessageBox.Warning, tr("Mappatura di VirtualDJ da aggiornare"), tr(
        "Questa versione di BrainDJ usa una nuova mappatura della tastiera di VirtualDJ, ma in VirtualDJ c'è ancora "
        "quella vecchia.\n\nFinché non la aggiorni, alcuni comandi possono non arrivare o fare la cosa sbagliata e le "
        "nuove funzioni di BrainDJ non funzionano.\n\nChiudi VirtualDJ, premi «Aggiorna mappatura» e poi riapri "
        "VirtualDJ: la mappatura BrainDJ resta quella scelta, non serve selezionarla di nuovo."), parent=parent)
    update = box.addButton(tr("Aggiorna mappatura"), QMessageBox.AcceptRole)
    box.addButton(tr("Più tardi"), QMessageBox.RejectRole)
    box.setDefaultButton(update)
    box.exec()
    if box.clickedButton() is update and install_mapper(parent):
        QMessageBox.information(parent, tr("Mappatura di VirtualDJ da aggiornare"),
                                tr("Mappatura aggiornata: apri VirtualDJ per usarla."))
