-- Task 66, field outcome feedback: what was actually wrong, and whether the AI's probable cause was right.
-- Both are written by the person who sends the fix for approval. Old incidents stay empty.
alter table wg.incident add column confirmed_cause text;
alter table wg.incident add column ai_verdict text check (ai_verdict in ('correct', 'partly', 'wrong'));
