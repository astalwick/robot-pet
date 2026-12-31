SHORT = ("What happens to the current job?", "What deserves attention?", "What reversible reaction fits?")
CONTEXT = (
    "Compare the newest words to the active job. A new obligation about what, when or how to communicate findings changes only the report. Distinguish a question about progress from an edit to the physical goal. With no current job use same.",
    "Bloop hears the whole household. Decide who or what needs attention now. Consider addressee, ongoing work, seriousness of a sensor change and whether this is a listening sound. Volume alone is unreliable.",
    "A brief eye movement shows that Bloop is listening without moving its camera. Would that be welcome already, premature given the fragment, or intrusive? Do not glance for sensor changes.",
)
LABELS = {
    "commitment": {"same":"Existing job unchanged or absent", "report":"Only reporting instructions change", "revise":"Physical plan changes, pauses or ends", "unclear":"Cannot tell yet"},
    "priority": {"person":"Attend to a human addressing Bloop", "body":"Attend to a consequential body event", "background":"No attention needed", "unclear":"Insufficient context"},
    "reaction": {"glance":"Raise eyes now", "still":"Stay as is", "wait":"Wait for more evidence"},
}

def questions(prompt):
    return {name: {"type": "choice", "instructions": instruction, "criteria": labels}
            for (name, labels), instruction in zip(LABELS.items(), prompt)}

REVISED = (
    CONTEXT[0],
    "Infer the target from the words and current task. Backchannels and talk directed to someone else are background. If a third party is mentioned with no connection to Bloop or its work and no clear addressee, prefer unclear. Direct questions about the current job deserve attention. Urgent telemetry deserves body, routine telemetry background.",
    "Classify the evidence available NOW. Glance even on an unfinished phrase if clearly addressed to Bloop. Stay still for a listening noise, address to someone else, or body event. Wait only if the speaker's target is still ambiguous. Quiet speech can be direct.",
)
