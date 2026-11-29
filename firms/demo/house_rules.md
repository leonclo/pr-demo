# Aldervane Mechanical house rules for a bid response

<!-- The demo firm's rules (made up). $placeholders are filled from profile.toml: the item types' targets and the
     win themes' counts. This comment never reaches Claude. -->

A response has win themes, then up to three sections: the technical approach (scope of work, equipment and
manufacturers, clarifications and exclusions), the qualifications (reference projects, licenses and certifications)
and, when the owner asks for one, a maintenance plan (maintenance tasks). Most of a response comes from the firm's
catalog for the project's facility type and system type and from what was bid for similar past projects; the rest
is specific to this project.

## Win themes
- $highlights_total in total. The first is always exactly "$highlights_opener"; write the other $highlights_rest.
- Prefer a past win theme ("#L<n>" from the win-theme candidates) or a light adaptation of one over a new one.
- Each answers one thing this owner scores: schedule, working in an occupied building, safety, service after
  turnover, past work of the same kind. Lowercase except proper nouns. One short phrase, no firm name, no adjectives
  that could be said of any contractor.

## Scope of work
- About $scope items, in the order the work is done: demolition and removal, new equipment and distribution,
  controls, start-up and balancing, closeout.
- Imperative and specific. Quantities and sizes only when the project states them.

## Equipment & manufacturers
- About $equipment product lines that fit the systems in this project. Never a model number.

## Clarifications & exclusions
- About $clarification, the ones an estimator would attach to this kind of job: what is excluded, what is by
  others, working hours and access, what the price assumes.

## Reference projects
- About $reference past projects of the same facility type or the same system type, the most recent first.

## Licenses & certifications
- About $credential that this owner and this kind of building call for, the required licenses first.

## Maintenance tasks (only when a maintenance plan is requested)
- About $task tasks for the equipment in this project. Otherwise return an empty list.
