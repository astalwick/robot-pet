"""Judge the outcome of work independently of the model doing it."""

QUESTIONS = {
    "owed": {
        "type": "choice",
        "instructions": "What does Bloop still owe for THIS request? Ignore other conversations in the room. Use actual playback, not promises. Consider later corrections.",
        "criteria": {"work": "Physical work", "answer": "An answer or findings", "both": "Both",
                     "done": "Satisfied", "none": "Withdrawn, listening noise or addressed elsewhere", "unclear": "Unknown"},
    },
    "progress": {
        "type": "choice",
        "instructions": "Is the request being served? Eyes express but cannot inspect. The body can inspect with a camera. Trip acceptance does not establish arrival.",
        "criteria": {"useful": "Advancing the objective", "wait": "Legitimate wait", "missing": "Nothing relevant is happening",
                     "repeat": "Unproductive repetition", "blocked": "Failed prerequisite", "unclear": "Unknown"},
    },
    "speech": {
        "type": "choice",
        "instructions": "What needs a separate speaking turn at the next opening? Respect requests for quiet and other people's talk. Never repeat what was heard. Give a material obstacle priority over waiting for a final report.",
        "criteria": {"answer": "Answer a dropped question or deliver available missing findings",
                     "explain": "Tell the person about a material obstacle", "clarify": "Ask for needed clarification",
                     "quiet": "Leave quiet, already being answered, still working normally, or uncertain"},
    },
    "work": {
        "type": "choice",
        "instructions": "Only start a clearly requested and unclaimed physical job directed at Bloop. A verbal refusal or moving expressive eyes cannot take a photo. Never restart existing, finished or cancelled work.",
        "criteria": {"start": "One explicit physical request, no matching job, no inspection attempted",
                     "replan": "Current approach failed or is repeating and needs reconsideration",
                     "leave": "No new physical planning needed, or uncertain"},
    },
}
