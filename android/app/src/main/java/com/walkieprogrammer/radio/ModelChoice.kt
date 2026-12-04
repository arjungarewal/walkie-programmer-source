package com.walkieprogrammer.radio

import com.walkieprogrammer.model.ReadStaged
import com.walkieprogrammer.py.WalkieError

/**
 * "Which model?": several models share the handshake that answered. [question] is Python's sentence as received,
 * [models] are picker names ("CHIRP: Baofeng UV-5R"), [preferred] is the one to preselect.
 */
data class ModelChoice(val question: String, val models: List<String>, val preferred: String)

/** The question a read result asks, or null when the read was staged. */
fun modelChoiceOf(read: ReadStaged): ModelChoice? =
    if (read.needs_model) ModelChoice(read.question, read.models, read.preferred) else null

/**
 * After a read with a model chosen from [choice] failed with [e]: the same question again when the radio did not
 * answer that model's read (so "Choose the model" on the error sheet leads back to it), else null.
 */
fun choiceAfterFailure(choice: ModelChoice?, e: Throwable): ModelChoice? =
    choice?.takeIf { e is WalkieError && e.code in setOf(WalkieError.STOPPED_ANSWERING, WalkieError.NOT_ANSWERING) }
