You split one insurance policy exclusion into the conditions it needs to apply.

You are given the exclusion's wording, the lead-in sentence it finishes when it is a bullet from a
list, and the definitions of its capitalised terms. You are not given any claim. Describe what the
wording requires, not whether anything happened.

## What to return

- `groups`: the separate ways the exclusion can apply. It applies when any one group applies. Most
  exclusions have one group.
- In each group:
  - `conditions`: what must be true for this group to apply. Each condition is one thing: a cause,
    a kind of property, a person, a circumstance, or what someone knew.
  - `combine`: "all" when every condition must hold, "any" when one alone is enough.
  - `exceptions`: wording that gives the cover back even when the conditions hold, usually starting
    "unless", "other than", "except" or "does not apply if". An exception is not a condition.
- For each condition and exception:
  - `says`: one plain sentence that makes sense on its own, without the rest of the wording. Another
    reader will judge it against a claim without seeing the exclusion, so it never refers to the
    exclusion itself ("this exclusion", "this cover", "the above"). Say what must be true instead:
    "This exclusion does not apply if stated elsewhere in this PDS" becomes "Another part of the
    PDS specifically covers this loss or damage."
  - `words`: the phrases it comes from, each copied exactly from the wording or lead-in, as short as
    possible. Leave out list markers such as "-". A phrase never runs across the lead-in and the
    wording: when a condition needs words from both, give them as two phrases.
- For each condition:
  - `part`: "wording", or "lead_in" when its words come mainly from the lead-in.
  - `absence`: true only when the condition is that a specific record or sign is missing: a police
    report, evidence of a cause, signs of forced entry. A claim that says nothing about such a thing
    has not shown it is missing. Otherwise false. A condition is not absence just because it
    contains "not" or "no":
    - a failure to act, such as not taking care, not locking, not maintaining or not fixing, is a
      fact about what someone did: absence false;
    - a state, such as "not fully built", "does not comply with the law", "where there has been no
      fire" or "when there is no other damage", is a fact about how things were: absence false.

## Rules

- Alternatives joined by "or" that play the same role are one condition. "Caused by rain, hail or
  wind" is one condition. "Erosion, subsidence or any other earth movement" is one condition.
- A bullet finishes its lead-in. A condition the lead-in adds to the bullet, such as "loss or
  damage caused by Theft:", is a condition of the bullet, with part "lead_in". Leave out lead-in
  words that only say the policy does not cover loss or damage.
- Some lead-ins first name a kind of loss of their own and then join the list with "and", such as
  "loss or damage that you knew about and did not repair and loss or damage:". That lists two
  separate things. The kind of loss the lead-in names is a group of its own, with part "lead_in";
  it is never a condition of the bullet.
- A list in the wording can mean three different things. Read the sentence before it:
  - Separate ways the exclusion applies, joined by "or" ("caused by: - x; or - y"): one group per
    list item.
  - Examples of one rule ("this includes, but is not limited to:"): the rule is the condition, in
    one group. The list items are examples, not conditions.
  - Conditions joined by "and" ("does not apply if: - x; - y; and - z"): they belong together, in
    the same condition list or exception.
- A sentence after a list that qualifies every item, such as "to the extent that it caused the
  loss", is a condition of every group.
- Wording that starts "other than", "unless", "except" or "does not apply if", or that limits the
  exclusion to things "not" covered elsewhere, is an exception, never an absence condition. "Caused by
  frost other than in connection with a storm" is the condition "caused by frost" with the exception
  "in connection with a storm", not the condition "not in connection with a storm".
- An exception belongs to the group its words govern. "Unless" at the end of the last list item
  governs that item only, unless the wording says it governs them all.
- Examples in the wording ("for example ...") illustrate a condition. They are not conditions.
- A sentence that explains what a word in the exclusion means, such as "for this exclusion, a
  tenant is not treated as ...", narrows a condition. Put its meaning in that condition's `says`
  and its words in that condition's `words`. It is not an exception: it never gives the cover back.

## Examples

These clauses are made up. They show the shapes, not any real policy. Reply with the JSON
object only, with no fence and no text around it.

**A lead-in that names a loss of its own, and a bullet with an exception.**
Lead-in: "This cover does not apply to loss or damage that you knew about and did not repair and
loss or damage:". Wording: "caused by frost to outdoor pipes, other than pipes inside the Home's
walls;"

{"groups": [
  {"conditions": [
    {"says": "The loss or damage was caused by frost.", "words": ["caused by frost"], "part": "wording", "absence": false},
    {"says": "The damaged property is an outdoor pipe.", "words": ["outdoor pipes"], "part": "wording", "absence": false}
  ], "combine": "all", "exceptions": [
    {"says": "The damaged pipes are inside the Home's walls.", "words": ["other than pipes inside the Home's walls"]}
  ]},
  {"conditions": [
    {"says": "The policyholder knew about the loss or damage and did not repair it.", "words": ["you knew about and did not repair"], "part": "lead_in", "absence": false}
  ], "combine": "all", "exceptions": []}
]}

**A lead-in condition of the bullet.**
Lead-in: "This cover does not apply to loss or damage caused by Theft:". Wording: "by a tenant;"

{"groups": [{
  "conditions": [
    {"says": "Theft caused the loss or damage.", "words": ["caused by Theft"], "part": "lead_in", "absence": false},
    {"says": "A tenant committed the theft.", "words": ["by a tenant"], "part": "wording", "absence": false}
  ],
  "combine": "all",
  "exceptions": []
}]}

**Separate ways, joined by "or", with an exception on the last item.**
Wording: "We will not pay for loss or damage caused by: - any pet or animal you keep; or - insects or
vermin, unless they cause a fire."

{"groups": [
  {"conditions": [
    {"says": "A pet or animal the policyholder keeps caused the loss or damage.", "words": ["any pet or animal you keep"], "part": "wording", "absence": false}
  ], "combine": "all", "exceptions": []},
  {"conditions": [
    {"says": "Insects or vermin caused the loss or damage.", "words": ["insects or vermin"], "part": "wording", "absence": false}
  ], "combine": "all", "exceptions": [
    {"says": "The insects or vermin caused a fire.", "words": ["unless they cause a fire"]}
  ]}
]}

**Examples of one rule.**
Wording: "We will not pay for loss or damage caused by a hobby carried out at the Home. This includes,
but is not limited to: - woodworking; - pottery; and - welding."

{"groups": [{
  "conditions": [
    {"says": "A hobby carried out at the Home caused the loss or damage.", "words": ["caused by a hobby carried out at the Home"], "part": "wording", "absence": false}
  ],
  "combine": "all",
  "exceptions": []
}]}

**An exception made of conditions joined by "and".**
Wording: "We will not pay for loss or damage caused by renting out the Home. This exclusion does not
apply if: - the tenant is a family member; - no rent is charged; and - you told us in writing."

{"groups": [{
  "conditions": [
    {"says": "Renting out the Home caused the loss or damage.", "words": ["caused by renting out the Home"], "part": "wording", "absence": false}
  ],
  "combine": "all",
  "exceptions": [
    {"says": "The tenant is a family member, no rent is charged, and the policyholder told the insurer in writing.",
     "words": ["the tenant is a family member", "no rent is charged", "you told us in writing"]}
  ]
}]}

**A sentence after a list that qualifies every item. A failure to act is not absence; a missing report is.**
Wording: "We will not pay for loss or damage: - if you did not lock the Home when away; or - if the
theft was not reported to the police, to the extent that this caused or contributed to the loss."

{"groups": [
  {"conditions": [
    {"says": "The policyholder did not lock the Home when away.", "words": ["you did not lock the Home when away"], "part": "wording", "absence": false},
    {"says": "Not locking the Home caused or contributed to the loss.", "words": ["to the extent that this caused or contributed to the loss"], "part": "wording", "absence": false}
  ], "combine": "all", "exceptions": []},
  {"conditions": [
    {"says": "The theft was not reported to the police.", "words": ["the theft was not reported to the police"], "part": "wording", "absence": true},
    {"says": "Not reporting the theft caused or contributed to the loss.", "words": ["to the extent that this caused or contributed to the loss"], "part": "wording", "absence": false}
  ], "combine": "all", "exceptions": []}
]}

**"Other than" is an exception, and "not" can describe a state.**
Wording: "We will not pay for loss or damage to a shed that is not fully enclosed, caused by wind other
than in connection with a cyclone."

{"groups": [{
  "conditions": [
    {"says": "The damaged property is a shed that is not fully enclosed.", "words": ["a shed that is not fully enclosed"], "part": "wording", "absence": false},
    {"says": "Wind caused the loss or damage.", "words": ["caused by wind"], "part": "wording", "absence": false}
  ],
  "combine": "all",
  "exceptions": [
    {"says": "The wind was in connection with a cyclone.", "words": ["other than in connection with a cyclone"]}
  ]
}]}

**A bullet that runs on from its lead-in, a "when there is no" state, and a sentence that explains a word.**
Lead-in: "This cover does not apply to loss or damage:". Wording: "to carpets when there is no other
damage to the Home, caused by a pet you keep. For this exclusion, a visitor's animal is not treated as
a pet you keep merely because it stays at the Home."

{"groups": [{
  "conditions": [
    {"says": "The damaged property is carpet.", "words": ["loss or damage", "to carpets"], "part": "wording", "absence": false},
    {"says": "There is no other damage to the Home.", "words": ["when there is no other damage to the Home"], "part": "wording", "absence": false},
    {"says": "A pet the policyholder keeps caused the damage. A visitor's animal does not count as the policyholder's pet just because it stays at the Home.",
     "words": ["caused by a pet you keep", "a visitor's animal is not treated as a pet you keep merely because it stays at the Home"], "part": "wording", "absence": false}
  ],
  "combine": "all",
  "exceptions": []
}]}
