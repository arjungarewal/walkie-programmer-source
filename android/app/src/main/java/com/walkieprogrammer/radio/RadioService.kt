package com.walkieprogrammer.radio

import android.content.Context
import android.os.Build
import android.util.Log
import com.walkieprogrammer.BuildConfig
import com.walkieprogrammer.model.AssignResult
import com.walkieprogrammer.model.CopyResult
import com.walkieprogrammer.model.CopyTarget
import com.walkieprogrammer.model.ImportResult
import com.walkieprogrammer.model.ModelList
import com.walkieprogrammer.model.MoveReport
import com.walkieprogrammer.model.OtherBackup
import com.walkieprogrammer.model.PackageResult
import com.walkieprogrammer.model.PlanFit
import com.walkieprogrammer.model.PlanImport
import com.walkieprogrammer.model.PlanPage
import com.walkieprogrammer.model.PlanSaved
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.model.ReadStaged
import com.walkieprogrammer.model.Row
import com.walkieprogrammer.model.SavedFile
import com.walkieprogrammer.model.WriteResult
import com.walkieprogrammer.py.CancelToken
import com.walkieprogrammer.py.Progress
import com.walkieprogrammer.py.PyApi
import com.walkieprogrammer.py.PythonHost
import com.walkieprogrammer.py.RadioApi
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.serial.BleRadio
import com.walkieprogrammer.serial.BleRadios
import com.walkieprogrammer.serial.BleSerialDevice
import com.walkieprogrammer.serial.FakeSerialDevice
import com.walkieprogrammer.serial.SerialDevice
import com.walkieprogrammer.serial.UsbDevices
import com.walkieprogrammer.serial.UsbPort
import com.walkieprogrammer.ui.Texts
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import java.io.File

const val AUTO = RadioApi.AUTO_MODEL
const val DEMO_PORT_ID = "demo:bf888sd"
const val DEMO_LABEL = "demo radio"
const val DEMO_UV5R_LABEL = "demo UV-5R family"
const val DEMO_SILENT_LABEL = "demo radio that never answers"
/** A Bluetooth port's id is this prefix plus the device's address. */
const val BLE_PORT_PREFIX = "ble:"

/**
 * Debug build only: which radio the demo port pretends to be. [RECORDED_888SD] replays the recorded BF-888SD session;
 * [UV5R_FAMILY] answers only the UV-5R family handshake, so Read ends in "Which model?"; [SILENT] answers nothing, so
 * Read walks the whole search and ends in "isn't answering" (the time that takes is the docs' search bound).
 */
enum class DemoKind(val label: String) { RECORDED_888SD(DEMO_LABEL), UV5R_FAMILY(DEMO_UV5R_LABEL), SILENT(DEMO_SILENT_LABEL) }
/** The status line when something is pressed before Python has started. */
const val STARTING_TEXT = "Starting. Try again in a moment."

data class ProgressState(val cur: Int, val total: Int, val msg: String)

/** What the cable line on Home says. */
sealed class Cable {
    /** No USB-serial cable attached. */
    data object None : Cable()
    /** This phone has no USB host mode. */
    data object NoHost : Cable()
    /** A cable we may use (the first one when several are attached; the debug build's demo radio counts). */
    data class Found(val label: String) : Cable()
    /** A cable is attached but Android has not granted access yet; pressing Read asks. */
    data class AskPermission(val label: String) : Cable()
    /** A radio picked under "Radios nearby" is the port ([label]: [Texts.bluetoothLabel], the name and the address tail); USB events leave it alone. */
    data class Bluetooth(val label: String) : Cable()
}

/** The label of the port in use (a cable we may use, or a Bluetooth radio), else "". */
fun Cable.portLabel(): String = when (this) {
    is Cable.Found -> label
    is Cable.Bluetooth -> label
    is Cable.AskPermission, Cable.NoHost, Cable.None -> ""
}

/**
 * A modal message that is not a radio error: the CHIRP experimental-driver notice, Lab and CHIRP results.
 * [onCancel] runs when a [cancelable] notice is cancelled or dismissed without OK.
 */
data class Notice(
    val title: String,
    val text: String,
    val onOk: (() -> Unit)? = null,
    val okLabel: String = ErrorButtons.OK,
    val cancelable: Boolean = false,
    val onCancel: (() -> Unit)? = null,
)

/**
 * CHIRP's experimental-driver notice for [model]: Continue acknowledges it ([acknowledge]) and runs [run]; Cancel
 * runs [onCancel] (for a model chosen in "Which model?", that question comes back).
 */
fun experimentalNotice(model: String, text: String, acknowledge: (String) -> Unit, run: () -> Unit, onCancel: (() -> Unit)? = null): Notice =
    Notice("CHIRP driver notice", text, onOk = { acknowledge(model); run() }, okLabel = "Continue", cancelable = true, onCancel = onCancel)

data class UiState(
    val ready: Boolean = false,
    val busy: Boolean = false,
    val busyLabel: String = "",
    val progress: ProgressState? = null,
    val status: String = "Starting",
    val radios: List<RadioSummary> = emptyList(),
    val openRadioId: String? = null,
    val page: RadioPage? = null,
    val cable: Cable = Cable.None,
    val ports: List<UsbPort> = emptyList(),
    /** The port jobs use: the first attached cable, else (debug build) [DEMO_PORT_ID], else null. */
    val selectedPortId: String? = null,
    /** A read (or opened file) waiting for the answer to "Which radio?". */
    val pendingRead: ReadStaged? = null,
    /** A read that found a family of several models, waiting for the answer to "Which model?" (nothing is staged). */
    val modelChoice: ModelChoice? = null,
    val error: UserFacingError? = null,
    val notice: Notice? = null,
    val models: ModelList? = null,
    val pythonInfo: String = "",
    /**
     * Bumped whenever a radio's page is opened on purpose (an opened file, a CSV import, a radio picked on Home):
     * the UI switches to the Radios tab even when that radio was already the open one.
     */
    val showRadioTick: Int = 0,
    /** A received plan file that is a newer version of one the app has, staged and waiting for the user's yes. */
    val planImport: PlanImport? = null,
    /** Bumped whenever the plan list changed (saved, imported, replaced, deleted), so an open plan list reloads. */
    val plansTick: Int = 0,
) {
    /** A Bluetooth radio is the port (the Lab is off, the write confirmation names the device). */
    val bluetooth: Boolean get() = cable is Cable.Bluetooth
}

/**
 * The one place that talks to Python and the cable, organised around the user's named radios (`radio_api`).
 * One serial job at a time ([run]); Python owns the registry, backups and working copies, so nothing here is
 * saved: after any change the radio list and the open page are re-read from Python.
 */
object RadioService {
    private const val TAG = "RadioService"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    /** `android_api`: Lab, CHIRP library, data-folder listing, model list, driver notices. */
    lateinit var api: PyApi
        private set
    /** `radio_api`: everything about the user's radios. */
    lateinit var radioApi: RadioApi
        private set
    lateinit var usb: UsbDevices
        private set
    /** The Bluetooth LE scan behind "Radios nearby". */
    lateinit var ble: BleRadios
        private set
    /**
     * The radio picked under "Radios nearby" while it is the port ([useBluetooth]), with the scan's device object the
     * connection is made with; null: the cable path. Written on the main thread, read by a job on IO. Not kept across
     * app restarts.
     */
    @Volatile private var bluetoothChoice: BleRadio? = null
    private lateinit var appContext: Context
    private var job: Job? = null
    /** One Python mutation at a time: jobs hold it throughout, actions and mutating calls per call. */
    private val gate = PythonGate()
    private var cancel: CancelToken? = null
    private val acknowledged = mutableSetOf<String>()
    /** Debug build only: what the demo port answers like ([toggleDemoKind]). */
    @Volatile private var demoKind = DemoKind.RECORDED_888SD

    fun init(context: Context) {
        if (::appContext.isInitialized) return
        appContext = context.applicationContext
        api = PyApi(appContext)
        radioApi = RadioApi(appContext)
        usb = UsbDevices(appContext)
        ble = BleRadios(appContext)
        usb.register()
        scope.launch { usb.ports.collect { ports -> onPorts(ports) } }
        scope.launch {
            try {
                val (info, models, radios) = withContext(Dispatchers.IO) { Triple(api.initInfo(), api.listModels(), radioApi.radios()) }
                _state.update {
                    it.copy(ready = true, models = models, radios = radios, pythonInfo = "python ${info.python}, ${info.radios} models",
                        status = "Ready.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "python failed to start", e)
                val p = presentUnexpected(null)
                _state.update { it.copy(status = p.status, error = p.error) }
            }
        }
    }

    // ------------------------------------------------------------------ the cable
    /**
     * A USB attach, detach or permission event. With a Bluetooth radio chosen ([bluetoothChoice]) only the port list
     * changes: the cable line and the port jobs use stay the Bluetooth ones until [useCable].
     */
    private fun onPorts(ports: List<UsbPort>) {
        val first = ports.firstOrNull()
        val cable = when {
            first != null -> if (first.hasPermission) Cable.Found(first.label) else Cable.AskPermission(first.label)
            BuildConfig.DEBUG -> Cable.Found(demoKind.label)
            !usb.hasUsbHost -> Cable.NoHost
            else -> Cable.None
        }
        val onBluetooth = bluetoothChoice != null
        _state.update { s ->
            if (onBluetooth) return@update s.copy(ports = ports)
            // the "N cables found" note only when the set of cables changed (a permission grant re-emits the same set)
            val changed = ports.map { it.id }.toSet() != s.ports.map { it.id }.toSet()
            s.copy(ports = ports, cable = cable, selectedPortId = first?.id ?: if (BuildConfig.DEBUG) DEMO_PORT_ID else null,
                status = if (changed && first != null && ports.size > 1 && !s.busy) "${ports.size} cables found; using ${first.label}" else s.status)
        }
    }

    /**
     * Make [radio] (picked under "Radios nearby") the port: the cable line reads "Bluetooth: <label> (tap to change)"
     * and Read and Write use it until [useCable]. Refused (status "Busy: <label>") while a job runs.
     */
    fun useBluetooth(radio: BleRadio) {
        if (refuseIfBusy()) return
        bluetoothChoice = radio
        val label = Texts.bluetoothLabel(radio.name, radio.address)
        _state.update { it.copy(cable = Cable.Bluetooth(label), selectedPortId = BLE_PORT_PREFIX + radio.address) }
    }

    /** Back to the cable path: the cable line and the port follow the USB cables again. Refused while a job runs. */
    fun useCable() {
        if (refuseIfBusy()) return
        bluetoothChoice = null
        onPorts(_state.value.ports)
    }

    private fun refuseIfBusy(): Boolean {
        val s = _state.value
        if (s.busy) setStatus("Busy: ${s.busyLabel}")
        return s.busy
    }

    fun refreshPorts() = usb.refresh()

    /**
     * Debug build only (a long press on Home's cable line): switch the demo port to the next [DemoKind] (the recorded
     * BF-888SD, a radio that answers only the UV-5R family handshake, a radio that never answers). Ignored in release
     * builds and while a job runs.
     */
    fun toggleDemoKind() = setDemoKind(DemoKind.entries[(demoKind.ordinal + 1) % DemoKind.entries.size])

    /** Debug build only: make the demo port answer like [kind] (tests start from a known one). */
    fun setDemoKind(kind: DemoKind) {
        if (!BuildConfig.DEBUG || _state.value.busy) return
        demoKind = kind
        onPorts(_state.value.ports)
        setStatus(Texts.demoPort(demoKind.label))
    }

    private fun selectedDevice(): SerialDevice {
        val id = _state.value.selectedPortId ?: throw WalkieError("UserError", noCableText(_state.value.cable), code = WalkieError.NOT_ANSWERING)
        if (id == DEMO_PORT_ID) {
            if (demoKind == DemoKind.UV5R_FAMILY) return FakeSerialDevice.uv5rFamily()
            if (demoKind == DemoKind.SILENT) return FakeSerialDevice.silent()
            val readLog = appContext.assets.open("fixtures/bf888sd_read_session.log").bufferedReader().readText()
            val writeLog = appContext.assets.open("fixtures/bf888sd_write_session.log").bufferedReader().readText()
            return FakeSerialDevice.demoRadio(readLog, writeLog)
        }
        if (id.startsWith(BLE_PORT_PREFIX)) {
            val address = id.removePrefix(BLE_PORT_PREFIX)
            val label = (_state.value.cable as? Cable.Bluetooth)?.label ?: address
            // the scan's own device object (it knows the address type); without one the device is looked up by address
            val scanned = bluetoothChoice?.takeIf { it.address == address }?.device
            return BleSerialDevice(appContext, address, label, scanned)
        }
        val port =_state.value.ports.firstOrNull { it.id == id }
            ?: throw WalkieError("UserError", "The cable was unplugged. Plug it back in and try again.", code = WalkieError.NOT_ANSWERING)
        return usb.open(port)
    }

    private fun noCableText(cable: Cable): String = when (cable) {
        Cable.NoHost -> "This phone has no USB host mode, so it cannot talk to a programming cable."
        else -> "No cable: plug the programming cable into the USB-C port and try again."
    }

    /** Ask Android for access to the cable when needed; false when the user refused (or did not answer). */
    private suspend fun ensurePermission(): Boolean {
        val id = _state.value.selectedPortId ?: return true
        if (id == DEMO_PORT_ID) return true
        // a Bluetooth port needs no USB access (its own permission is checked by bluetoothCheck)
        if (id.startsWith(BLE_PORT_PREFIX)) return true
        val port =_state.value.ports.firstOrNull { it.id == id } ?: return true
        if (port.hasPermission) return true
        setStatus("Waiting for USB access")
        return usb.requestPermission(port)
    }

    /**
     * Before a job on a Bluetooth port, before Python runs: the error to show when the permission a connection needs
     * is missing or the phone's Bluetooth is off ([bluetoothPreflight]); null when the job may start, and for a cable.
     */
    private fun bluetoothCheck(): WalkieError? {
        val id = _state.value.selectedPortId ?: return null
        if (!id.startsWith(BLE_PORT_PREFIX)) return null
        return bluetoothPreflight(ble.hasJobPermissions(), ble.enabled, Build.VERSION.SDK_INT)
    }

    /**
     * The safety net after a job: close its Bluetooth device. Python closes the device on every path it knows, but a
     * connection left open keeps the radio connected, and a connected radio stops advertising. Closing twice is
     * harmless; a failure is logged, never shown.
     */
    private fun closeAfterJob(device: SerialDevice?) {
        if (device !is BleSerialDevice) return
        try {
            device.close()
        } catch (e: Exception) {
            Log.w(TAG, "closing the Bluetooth device after the job failed", e)
        }
    }

    // ------------------------------------------------------------------ small state helpers
    fun dismissError() = _state.update { it.copy(error = null) }
    fun dismissNotice() = _state.update { it.copy(notice = null) }

    /** Cancel a notice: close it and run its [Notice.onCancel]. */
    fun cancelNotice() {
        val notice = _state.value.notice ?: return
        dismissNotice()
        notice.onCancel?.invoke()
    }
    fun notify(notice: Notice) = _state.update { it.copy(notice = notice) }
    fun setStatus(text: String) = _state.update { it.copy(status = text) }

    private fun present(e: Throwable, retry: (() -> Unit)?, onModelChosen: ((String) -> Unit)? = null, showRaw: Boolean = false) {
        if (e is WalkieError && isUnexpected(e)) Log.e(TAG, "unexpected Python error ${e.kind}: ${e.text}", e)
        val p = if (e is WalkieError) presentError(e, retry, onModelChosen, showRaw) else {
            Log.e(TAG, "unexpected failure", e)
            presentUnexpected(retry)
        }
        _state.update { it.copy(status = p.status, error = p.error ?: it.error) }
    }

    /** Map a failure to the error sheet (or, for `cancelled`, the status line alone). */
    fun presentError(e: WalkieError, retry: (() -> Unit)?) = present(e, retry)

    /** The same for any failure a dialog does not show itself (a non-[WalkieError] becomes the plain internal sentence). */
    fun presentFailure(e: Throwable) = present(e, null)

    /** True (and the status "Busy: <label>", or [STARTING_TEXT]) while a job runs, or while Python is still starting. */
    private fun refuseWhileBusy(): Boolean {
        val s = _state.value
        if (s.busy) { setStatus("Busy: ${s.busyLabel}"); return true }
        if (!s.ready) { setStatus(STARTING_TEXT); return true }
        return false
    }

    private fun busyError(): WalkieError = WalkieError("UserError", "Busy: ${_state.value.busyLabel}", code = "busy")

    // ------------------------------------------------------------------ jobs
    private fun progress(): Progress = Progress { cur, total, msg ->
        scope.launch { _state.update { it.copy(progress = ProgressState(cur, total, msg), status = msg) } }
    }

    /**
     * Run one job; refuses (status "Busy: <label>") while another runs. `block` runs on IO and returns the status
     * text. Failures go to the error sheet with [retry] behind "Try again" and [onModelChosen] behind "Choose the
     * model". A refused USB permission is the `usb_refused` error; on a Bluetooth port, Bluetooth switched off or its
     * permission missing is an error of its own before Python runs ([bluetoothCheck]), and the device is closed once
     * the job has ended ([closeAfterJob]). [after] runs on Main once the radios are re-read.
     * [showRaw] (the Lab only) shows a RadioError's or LinkError's own text rather than the generic sentence.
     * Returns false when refused.
     */
    fun run(
        label: String,
        needsDevice: Boolean = true,
        retry: (() -> Unit)? = null,
        onModelChosen: ((String) -> Unit)? = null,
        after: (() -> Unit)? = null,
        showRaw: Boolean = false,
        block: suspend (SerialDevice?, Progress, CancelToken) -> String,
    ): Boolean {
        if (refuseWhileBusy()) return false
        val token = CancelToken()
        cancel = token
        _state.update { it.copy(busy = true, busyLabel = label, progress = null, error = null) }
        job = scope.launch {
            gate.mutate {   // waits for an action already in flight; actions started from now on are refused (busy)
                try {
                    if (needsDevice) bluetoothCheck()?.let { throw it }
                    if (needsDevice && !ensurePermission()) throw usbRefused()
                    val result = withContext(Dispatchers.IO) {
                        val device = if (needsDevice) selectedDevice() else null
                        try {
                            block(device, progress(), token)
                        } finally {
                            // only here, after the Python call has returned or thrown: never under a device in use
                            closeAfterJob(device)
                        }
                    }
                    _state.update { it.copy(status = result) }
                } catch (e: Exception) {
                    present(e, retry, onModelChosen, showRaw)
                } finally {
                    _state.update { it.copy(busy = false, busyLabel = "", progress = null) }
                    cancel = null
                }
            }
            reloadQuietly()
            after?.invoke()
        }
        return true
    }

    fun cancelJob() {
        cancel?.cancel() ?: return
        setStatus("Cancelling after the current block")
    }

    /** A quick Python call that needs no cable: under the gate, on IO, errors to the sheet, then refresh, then [onDone]. */
    private fun action(retry: (() -> Unit)? = null, onDone: (() -> Unit)? = null, block: suspend () -> String?) {
        if (refuseWhileBusy()) return
        scope.launch {
            try {
                val status = gate.mutate { withContext(Dispatchers.IO) { block() } }
                if (status != null) setStatus(status)
            } catch (e: Exception) {
                present(e, retry)
            }
            reloadQuietly()
            onDone?.invoke()
        }
    }

    /** A read for a caller that shows the error itself (copy preview, targets): refused while busy. */
    private suspend fun <T> query(block: () -> T): T {
        if (_state.value.busy) throw busyError()
        return withContext(Dispatchers.IO) { block() }
    }

    /** A change for a caller that shows the error itself (editor fields): refused while busy, under the gate. */
    private suspend fun <T> mutation(block: () -> T): T {
        if (_state.value.busy) throw busyError()
        return gate.mutate { withContext(Dispatchers.IO) { block() } }
    }

    private suspend fun reloadQuietly() {
        try { reload() } catch (e: Exception) { Log.w(TAG, "refresh failed", e) }
    }

    /** Re-read the radio list and the open page from Python (a deleted radio closes its page). */
    private suspend fun reload() {
        val id = _state.value.openRadioId
        val (radios, page) = withContext(Dispatchers.IO) {
            val radios = radioApi.radios()
            val page = id?.takeIf { open -> radios.any { it.id == open } }?.let { radioApi.radioPage(it) }
            radios to page
        }
        _state.update { s ->
            if (s.openRadioId != id) s.copy(radios = radios)
            else s.copy(radios = radios, page = page, openRadioId = page?.id)
        }
    }

    fun refreshRadios() = scope.launch { reloadQuietly() }
    fun refreshPage() = scope.launch { reloadQuietly() }

    fun refreshModelsAsync() = scope.launch {
        try {
            val models = withContext(Dispatchers.IO) { api.listModels() }
            _state.update { it.copy(models = models) }
        } catch (e: Exception) {
            presentFailure(e)
        }
    }

    // ------------------------------------------------------------------ experimental warnings
    /**
     * CHIRP marks many drivers experimental; show its text once per driver per process. Returns null when nothing
     * needs acknowledging; otherwise the dialog text (the caller shows a Notice whose OK re-invokes the action).
     */
    suspend fun experimentalText(model: String, action: String): String? {
        if (model == AUTO || model in acknowledged) return null
        return withContext(Dispatchers.IO) {
            val text = try { api.experimentalWarning(model) } catch (_: Exception) { null } ?: return@withContext null
            val instr = try { api.instructions(model, action) } catch (_: Exception) { "" }
            "$model\n\n${text.trim()}\n\n${instr.trim()}".trim()
        }
    }

    fun acknowledge(model: String) {
        acknowledged += model
    }

    /** Ask for acknowledgement first (if needed), then run `action`; [onCancel] runs when the notice is cancelled. */
    suspend fun withExperimentalCheck(model: String, action: String, onCancel: (() -> Unit)? = null, run: () -> Unit) {
        val text = experimentalText(model, action)
        if (text == null) run() else _state.update {
            it.copy(notice = experimentalNotice(model, text, ::acknowledge, run, onCancel))
        }
    }

    // ------------------------------------------------------------------ reading and "which radio?"
    /**
     * Read whatever radio is on the cable (or [model]); on success the Which-radio question opens ([UiState.pendingRead]).
     * When several models share the handshake that answered, the "Which model?" question opens instead
     * ([UiState.modelChoice]) and nothing is staged. [choice] is the question [model] was chosen from: when the radio
     * does not answer that model's read, the question comes back (behind the error sheet's "Choose the model").
     */
    fun readFromRadio(model: String = AUTO, choice: ModelChoice? = null): Boolean =
        run("Reading", retry = { readFromRadio(model, choice) }, onModelChosen = { chooseModelAndRead(it) }) { device, progress, token ->
            _state.update { it.copy(modelChoice = null) }
            val staged = try {
                radioApi.read(device!!, progress, token, model, _state.value.cable.portLabel())
            } catch (e: Exception) {
                choiceAfterFailure(choice, e)?.let { again -> _state.update { it.copy(modelChoice = again) } }
                throw e
            }
            val question = modelChoiceOf(staged)
            if (question != null) {
                _state.update { it.copy(modelChoice = question) }
                return@run staged.question
            }
            _state.update { it.copy(pendingRead = staged) }
            Texts.found(staged.model)
        }

    /**
     * A model chosen in the picker or in "Which model?": read with that driver (CHIRP's experimental notice first,
     * once). An open "Which model?" question closes and is handed to the read, so a failed read can ask it again.
     */
    fun chooseModelAndRead(model: String) {
        val choice = _state.value.modelChoice
        _state.update { it.copy(error = null, modelChoice = null) }
        // cancelling CHIRP's notice, or a read refused because a job is running, puts the "Which model?" question
        // back, nothing lost (the read's own job clears it once it really starts)
        val restore = choice?.let { c -> { _state.update { it.copy(modelChoice = c) } } }
        scope.launch {
            withExperimentalCheck(model, "download", onCancel = restore) { if (!readFromRadio(model, choice)) restore?.invoke() }
        }
    }

    /** Cancel "Which model?": nothing was read, nothing is kept. */
    fun dismissModelChoice() = _state.update { it.copy(modelChoice = null) }

    /**
     * Answer "Which radio?": an existing radio ([radioId]) or a new one named [newName]; then open its page.
     * [replaceEdits]: the user agreed that an opened file replaces the radio's unwritten edits (else the core refuses).
     */
    fun assign(radioId: String, newName: String, replaceEdits: Boolean = false): Unit {
        val pending = _state.value.pendingRead ?: return
        action(retry = { assign(radioId, newName, replaceEdits) }) {
            // a second tap queued behind the first finds the question already answered
            if (_state.value.pendingRead?.staged != pending.staged) return@action null
            val res: AssignResult = radioApi.assign(pending.staged, radioId, newName, replaceEdits)
            val page = radioApi.radioPage(res.radio_id)
            _state.update { it.copy(pendingRead = null, openRadioId = page.id, page = page, showRadioTick = it.showRadioTick + 1) }
            res.banner
        }
    }

    /** Cancel the question: a read stays under Files > Other backups as unassigned (Python keeps the file). */
    fun dismissPendingRead() {
        val had = _state.value.pendingRead ?: return
        _state.update { it.copy(pendingRead = null, status = if (had.source.isEmpty()) "The read is kept under Other backups." else it.status) }
    }

    // ------------------------------------------------------------------ one radio
    fun openRadio(id: String) = action {
        val page = radioApi.radioPage(id)
        _state.update { it.copy(openRadioId = page.id, page = page, showRadioTick = it.showRadioTick + 1) }
        null
    }

    fun closeRadio() {
        _state.update { it.copy(openRadioId = null, page = null) }
        refreshRadios()
    }

    fun rename(id: String, name: String): Unit = action(retry = { rename(id, name) }) { radioApi.rename(id, name); null }

    fun deleteRadio(id: String, deleteBackups: Boolean) = action {
        radioApi.deleteRadio(id, deleteBackups)
        if (_state.value.openRadioId == id) _state.update { it.copy(openRadioId = null, page = null) }
        null
    }

    fun discardEdits(id: String) = action { radioApi.discardEdits(id) }

    /**
     * Identify, back up, write, verify (all in Python); [onDone] gets the result on the main thread. [retry] is what
     * the error sheet's "Try again" does: the UI passes one that shows the Write sheet again (its confirm, steps and
     * Cancel), never a bare re-write; null offers no Try again.
     */
    fun write(id: String, onDone: (WriteResult) -> Unit, retry: (() -> Unit)? = null): Unit {
        val model = _state.value.radios.firstOrNull { it.id == id }?.model ?: _state.value.page?.model ?: AUTO
        scope.launch {
            withExperimentalCheck(model, "upload") {
                // "Choose the model" (offered when the radio refused a CHIRP upload) reads the radio with the chosen model
                run("Writing", retry = retry, onModelChosen = { chooseModelAndRead(it) }) { device, progress, token ->
                    val result = radioApi.write(device!!, id, progress, token)
                    withContext(Dispatchers.Main) { onDone(result) }
                    result.banner
                }
            }
        }
    }

    // ------------------------------------------------------------------ editing (callers show field errors themselves)
    suspend fun editChannel(id: String, number: Int, fields: JsonElement): Row =
        mutation { radioApi.editChannel(id, number, fields) }.also { reloadQuietly() }
    suspend fun clearChannels(id: String, numbers: List<Int>): Int = mutation { radioApi.clearChannels(id, numbers) }.also { reloadQuietly() }
    suspend fun bulkEdit(id: String, numbers: List<Int>, fields: JsonElement): Int =
        mutation { radioApi.bulkEdit(id, numbers, fields) }.also { reloadQuietly() }
    suspend fun moveChannels(id: String, numbers: List<Int>, start: Int, preview: Boolean): MoveReport =
        (if (preview) query { radioApi.moveChannels(id, numbers, start, true) } else mutation { radioApi.moveChannels(id, numbers, start, false) }).also { if (!preview) reloadQuietly() }
    suspend fun firstFree(id: String): Int = query { radioApi.firstFree(id) }
    suspend fun defaultPrefix(id: String): String = query { radioApi.defaultPrefix(id) }
    /** Another radio's page (the copy sheet reads the target's name length from it). */
    suspend fun pageOf(id: String): RadioPage = query { radioApi.radioPage(id) }

    // ------------------------------------------------------------------ copying between radios
    suspend fun copyTargets(src: String): List<CopyTarget> = query { radioApi.copyTargets(src) }
    suspend fun copyPreview(src: String, dst: String, numbers: List<Int>, start: Int, prefix: String): CopyResult =
        query { radioApi.copyPreview(src, dst, numbers, start, prefix) }

    /** Copy, then open the target radio (its banner is the core's "copied in" text). */
    suspend fun copyApply(src: String, dst: String, numbers: List<Int>, start: Int, prefix: String): CopyResult {
        val res = mutation { radioApi.copyApply(src, dst, numbers, start, prefix) }
        val page = withContext(Dispatchers.IO) { radioApi.radioPage(dst) }
        _state.update { it.copy(openRadioId = page.id, page = page, status = res.banner) }
        reloadQuietly()
        showBanner(dst, res.banner)
        return res
    }

    /** Show [text] (a core sentence) as the open page's banner until the page is next re-read. */
    private fun showBanner(id: String, text: String) = _state.update { s ->
        val page = s.page
        if (page != null && page.id == id && text.isNotBlank()) s.copy(page = page.copy(banner = text)) else s
    }

    // ------------------------------------------------------------------ backups
    /** Make a backup the radio's channels (nothing is written); the core's sentence becomes the banner; then [onDone]. */
    fun restoreBackup(id: String, path: String, onDone: (() -> Unit)? = null) {
        if (refuseWhileBusy()) return
        scope.launch {
            try {
                val text = gate.mutate { withContext(Dispatchers.IO) { radioApi.restoreBackup(id, path) } }
                reloadQuietly()
                showBanner(id, text)
                setStatus(text)
                onDone?.invoke()
            } catch (e: Exception) {
                present(e, null)
                reloadQuietly()
            }
        }
    }
    fun deleteBackup(id: String, path: String) = action { radioApi.deleteBackup(id, path); null }
    suspend fun otherBackups(): List<OtherBackup> = query { radioApi.otherBackups() }
    fun adoptOther(path: String, id: String, onDone: (() -> Unit)? = null) = action(onDone = onDone) { radioApi.adoptOther(path, id).banner }
    fun deleteOther(path: String, onDone: (() -> Unit)? = null) = action(onDone = onDone) { radioApi.deleteOther(path); null }

    // ------------------------------------------------------------------ sharing and files
    private val sender: String
        get() = listOf(Build.MANUFACTURER, Build.MODEL).filter { !it.isNullOrBlank() }.distinct().joinToString(" ")

    /** Write the radio as a `.walkie` file in the exports folder (covered by the FileProvider); returns it. */
    suspend fun shareRadio(id: String): File = query { File(radioApi.shareRadio(id, "", sender)) }
    suspend fun shareBackup(id: String, path: String): File = query { File(radioApi.shareBackup(id, path, "", sender)) }

    /**
     * Import a received `.walkie` as a new radio (never merged; the core names it) and open it with the core's
     * "Received <name>" sentence as its banner. False (the file is not consumed) while a job runs.
     */
    fun importPackage(file: File): Boolean {
        var received: PackageResult? = null
        return run("Importing", needsDevice = false, retry = { importPackage(file) },
            after = { received?.let { showBanner(it.radio_id, it.banner) } }) { _, _, _ ->
            val res = radioApi.importPackage(file.absolutePath)
            val page = radioApi.radioPage(res.radio_id)
            _state.update { it.copy(openRadioId = page.id, page = page) }
            received = res
            res.banner
        }
    }

    /** "Busy: <label>" while a job runs, else null (a received file is dropped with this status). */
    fun busyText(): String? = _state.value.takeIf { it.busy }?.let { "Busy: ${it.busyLabel}" }

    /**
     * Open a `.bin`/`.img` (then the Which-radio question, [UiState.pendingRead]), a `.walkie` (a new radio) or a
     * `.walkieplan` / `.json` ([importPlan]; Python turns a project `.json` into its "not supported" sentence).
     */
    fun openFile(file: File, model: String = AUTO): Unit {
        if (file.name.endsWith(".walkie", ignoreCase = true)) { importPackage(file); return }
        if (file.name.endsWith(".walkieplan", ignoreCase = true) || file.name.endsWith(".json", ignoreCase = true)) { importPlan(file); return }
        dismissError()
        if (refuseWhileBusy()) return
        scope.launch {
            try {
                val staged = gate.mutate { withContext(Dispatchers.IO) { radioApi.openFile(file.absolutePath, model) } }
                _state.update { it.copy(pendingRead = staged, status = "Opened ${file.name}.") }
            } catch (e: Exception) {
                present(e, retry = { openFile(file, model) }, onModelChosen = { openFile(file, it) })
            }
        }
    }

    suspend fun importCsv(id: String, file: File, preview: Boolean): ImportResult =
        (if (preview) query { radioApi.importCsv(id, file.absolutePath, true) } else mutation { radioApi.importCsv(id, file.absolutePath, false) }).also { if (!preview) reloadQuietly() }
    suspend fun exportCsv(id: String, file: File): Int = query { radioApi.exportCsv(id, file.absolutePath) }
    suspend fun saveBin(id: String, file: File): Int = query { radioApi.saveBin(id, file.absolutePath) }
    suspend fun saveImg(id: String, file: File): Int = query { radioApi.saveImg(id, file.absolutePath) }
    suspend fun saveProject(id: String, file: File): Int = query { radioApi.saveProject(id, file.absolutePath) }

    /** Each file described as a saved radio (files that are not one are left out). */
    suspend fun findSaved(files: List<File>): List<SavedFile> =
        query { files.mapNotNull { radioApi.describeSaved(it.absolutePath) } }

    // ------------------------------------------------------------------ channel plans
    // Named, model-neutral channel lists (radio_api "channel plans"). Python owns the plan store; callers of the
    // suspend functions show their errors themselves, as for copying between radios.
    suspend fun plans(): List<PlanSummary> = query { radioApi.plans() }
    suspend fun planPage(id: String): PlanPage = query { radioApi.planPage(id) }

    /** What loading plan [planId] onto radio [radioId] would do (changes nothing); [slots] empty = the whole plan. */
    suspend fun planLoadPreview(radioId: String, planId: String, start: Int = 1, clearRest: Boolean = false, slots: List<Int> = emptyList()): PlanFit =
        query { radioApi.planLoadPreview(radioId, planId, start, clearRest, slots) }

    /**
     * Load the plan into the radio's working copy, then open that radio with the core's banner ("Loaded ..." or, when
     * nothing changed, "... is already on this radio"), exactly like [copyApply].
     */
    suspend fun planLoadApply(radioId: String, planId: String, start: Int = 1, clearRest: Boolean = false, slots: List<Int> = emptyList()): PlanFit {
        val res = mutation { radioApi.planLoadApply(radioId, planId, start, clearRest, slots) }
        val page = withContext(Dispatchers.IO) { radioApi.radioPage(radioId) }
        // the tick lands the app on the Radios tab and this page, also when the radio was already the open one
        _state.update { it.copy(openRadioId = page.id, page = page, status = res.banner, showRadioTick = it.showRadioTick + 1) }
        reloadQuietly()
        showBanner(radioId, res.banner)
        return res
    }

    /** Save the radio's channels as a new plan (or, with [versionOf], the next version of that plan). */
    suspend fun planFromRadio(radioId: String, name: String, description: String, versionOf: String = ""): PlanSaved {
        val res = mutation { radioApi.planFromRadio(radioId, name, description, versionOf) }
        _state.update { it.copy(plansTick = it.plansTick + 1, status = res.banner) }
        return res
    }

    /** Write the plan as a `.walkieplan` file in the exports folder (covered by the FileProvider); returns it. */
    suspend fun sharePlan(id: String): File = query { File(radioApi.planShare(id, "", sender)) }

    /** Delete a plan the user added (a built-in one is refused); returns the core's sentence, also the status. */
    suspend fun deletePlan(id: String): String {
        val text = mutation { radioApi.planDelete(id) }
        _state.update { it.copy(plansTick = it.plansTick + 1, status = text) }
        return text
    }

    /** "Not now" on a radio page's plan offer: that radio is not offered this version again; the page reloads. */
    fun declinePlanOffer(radioId: String, planId: String) = action { radioApi.planOfferDecline(radioId, planId); null }

    /**
     * Import a received plan file. A newer version of a plan the app has waits for the user's yes
     * ([UiState.planImport], then [confirmPlanImport] or [dismissPlanImport]); otherwise the core's banner becomes the
     * status. False (the file is not consumed) while a job runs.
     */
    fun importPlan(file: File): Boolean =
        run("Importing", needsDevice = false, retry = { importPlan(file) }) { _, _, _ -> planImported(radioApi.planImport(file.absolutePath)) }

    /** Yes to "Replace <plan> version N with version M?": imports the staged copy over the app's one. */
    fun confirmPlanImport() {
        val pending = _state.value.planImport ?: return
        replaceStagedPlan(pending)
    }

    private fun replaceStagedPlan(pending: PlanImport): Boolean =
        run("Importing", needsDevice = false, retry = { replaceStagedPlan(pending) }) { _, _, _ ->
            _state.update { it.copy(planImport = null) }
            planImported(radioApi.planImport(pending.staged, replace = true))
        }

    /** No to the replace question: nothing is saved (Python drops the staged copy at the next start). */
    fun dismissPlanImport() = _state.update { it.copy(planImport = null) }

    /** A `plan_import` result: "confirm" stages the question; "imported"/"replaced" bump [UiState.plansTick]. */
    private fun planImported(res: PlanImport): String {
        if (res.status == "confirm") {
            _state.update { it.copy(planImport = res) }
            return res.question
        }
        // an older replace question still waiting never outlives a later import
        _state.update { it.copy(planImport = null, plansTick = it.plansTick + 1) }
        return res.banner
    }

    val appDir: File get() = PythonHost.appDir(appContext)
}
