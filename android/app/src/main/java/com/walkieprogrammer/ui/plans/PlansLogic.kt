package com.walkieprogrammer.ui.plans

import com.walkieprogrammer.model.PlanPage
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.ui.Texts

/** Pure logic behind the Plans screen, a plan's page and the Save as a plan dialog (no Compose), tested on the JVM. */

/** A plan's line under its name: "Built-in · 17 channels · Version 2", then " · <date>" when it has one. */
fun planMeta(p: PlanSummary): String = Texts.planMeta(p.kind_text, p.channels, p.revision, p.updated_text)

/** The same line on the plan's own page. */
fun planMeta(p: PlanPage): String = Texts.planMeta(p.kind_text, p.channels, p.revision, p.updated_text)

/** Only a plan the user added can be deleted; a built-in one cannot. */
fun canDelete(plan: PlanSummary): Boolean = !plan.builtin

/**
 * Save is offered for a new plan ([newVersionOf] null) once it has a name, and for a new version ([newVersionOf] not
 * null) once a plan is chosen (an empty id means none is chosen yet); a new version may keep that plan's name.
 */
fun canSave(newVersionOf: String?, name: String): Boolean =
    if (newVersionOf == null) name.isNotBlank() else newVersionOf.isNotBlank()

/** The longest plan name the core accepts (`core/plans.py`); the name field takes no more. */
const val PLAN_NAME_MAX = 60

/** What the name field keeps of what was typed or pasted: at most [PLAN_NAME_MAX] characters. */
fun planNameInput(text: String): String = text.take(PLAN_NAME_MAX)

/** No-break space: the spaces inside one part of the meta line. */
private const val NO_BREAK = ' '

/** The meta line for the screen: each part ("27 Nov", "Added by you") keeps together; a wrap falls at a " · ". */
fun unbrokenParts(line: String): String = line.split(" · ").joinToString(" · ") { it.replace(' ', NO_BREAK) }
