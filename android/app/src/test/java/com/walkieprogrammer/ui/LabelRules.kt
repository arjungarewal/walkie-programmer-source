package com.walkieprogrammer.ui

import java.lang.reflect.Modifier

/** Test helper: the String constants of an `object` (by reflection), so a rule can be checked over all of them. */
object LabelRules {
    const val MAX_LABEL = 32   // fits one line of a button at 360 dp ("Copy channels between radios" is 28)

    fun constants(holder: Class<*>): List<String> =
        holder.declaredFields.filter { Modifier.isStatic(it.modifiers) && it.type == String::class.java }
            .map { it.isAccessible = true; it.get(null) as String }

    val labels: List<String> get() = constants(Labels::class.java)
    val texts: List<String> get() = constants(Texts::class.java)

    fun hasEllipsis(s: String): Boolean = s.contains("…") || s.contains("...")
}
