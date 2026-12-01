# Kaam Chalu Hai — UI/UX redesign brief

## First design question

Can someone find an infrastructure project near them and tell what is happening, what changed, and where that information came from? Design for that journey before redesigning the national dashboard or the specialist views.

The current home page combines local search, national statistics, transport modes, map controls, and recent changes. The first prototype should test whether giving search a clearer starting role makes local discovery easier without making the map hard to find. This is a design hypothesis, not a finding from user research.

## Prototype scope

| Screen | What to test |
| --- | --- |
| Home | Lead with “Find infrastructure projects near you.” Offer search by place, route, or project; keep browse-by-state and the national map available without requiring location permission. |
| Local results | Show what area the results cover, make transport and status filters clear, and offer list and map views. The list should work without map data. |
| Project detail | Put reported status, last update, and the latest known completion target up front. Separate observed progress from forecasts, show dated changes with sources, and distinguish missing information from a confirmed delay. |

Start with low-fidelity mobile wireframes, then adapt the same flow to desktop. Use a real highway project and a metro example so the design is not tied to one kind of record. Include a long translated label, a no-results search, and a project with no published completion date.

## Review criteria

- A first-time visitor can find a nearby project without opening the map or sharing their location.
- They can explain the project's status and find the source for its most recent update.
- The core flow works with a keyboard, does not rely on color to convey status, and remains usable on a narrow screen when the map cannot load.

Keep the data pipeline, public URLs, and localization in place during this phase. Navigation changes beyond this journey, tenders, and builder and agency directories can follow once the discovery flow is settled.
