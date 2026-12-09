//! Same tune or different? Compare two little phrases, not two individual
//! notes. See docs/research.md for the evidence and its limits.

use super::{lit, Game, Knobs, Question};
use crate::music::{Sound, Tone};
use crate::rng::Rng;

pub struct Tunes;

const ROOTS: [u8; 4] = [60, 62, 65, 67];
/// Distance below and above the shared first/last note: octave, fifth, third.
const GAPS: [(u8, u8); 3] = [(5, 7), (3, 4), (2, 2)];
const STEPS: &[&str] = &["An octave", "A fifth", "A third"];
const BEAT: f32 = 0.36;
const NOTE: f32 = 0.30;
const SECOND_PHRASE: f32 = 1.72;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Order {
    LowHigh,
    HighLow,
}

use Order::{HighLow, LowHigh};

/// Each root has the same four ordered pairs, with equal sampling weight.
/// Neither phrase (even the complete phrase) tells which answer to pick.
const PAIRS: [[Order; 2]; 4] = [
    [LowHigh, LowHigh],
    [HighLow, HighLow],
    [LowHigh, HighLow],
    [HighLow, LowHigh],
];

fn phrase(root: u8, (down, up): (u8, u8), order: Order) -> [u8; 4] {
    let (lo, hi) = (root - down, root + up);
    match order {
        LowHigh => [root, lo, hi, root],
        HighLow => [root, hi, lo, root],
    }
}

fn question_for(level: u8, case: usize) -> Question {
    let root = ROOTS[case / PAIRS.len()];
    let [first, second] = PAIRS[case % PAIRS.len()];
    let gap = GAPS[usize::from(level).min(GAPS.len() - 1)];
    let tones = [(0.0, first), (SECOND_PHRASE, second)]
        .into_iter()
        .flat_map(|(start, order)| {
            phrase(root, gap, order)
                .into_iter()
                .enumerate()
                .map(move |(i, pitch)| Tone::bar(pitch, start + i as f32 * BEAT, NOTE))
        })
        .collect();
    let answer = u8::from(first != second);
    Question::simple(answer, lit(answer, Sound::of(tones)))
}

impl Game for Tunes {
    fn slug(&self) -> &'static str {
        "tunes"
    }

    fn title(&self) -> &'static str {
        "Same tune or different?"
    }

    fn steps(&self) -> &'static [&'static str] {
        STEPS
    }

    fn targets(&self, _step: u8) -> Vec<u8> {
        vec![0, 1]
    }

    fn question(&self, k: Knobs, rng: &mut Rng, _prev: Option<&Question>) -> Question {
        question_for(k.level, rng.below(ROOTS.len() * PAIRS.len()))
    }

    fn answer_sound(&self, _k: Knobs, _target: u8) -> Sound {
        // A contact sound, not another example or a clue to the answer.
        self.hint()
    }

    fn hint(&self) -> Sound {
        Sound::of(vec![Tone::bar(72, 0.0, 0.32)])
    }

    fn limit_answer_runs(&self) -> bool {
        // Don't turn a run of three into a guarantee about the next answer.
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::music::Voice;
    use std::collections::BTreeMap;

    #[test]
    fn every_root_and_rung_has_both_answers_for_each_phrase_in_each_position() {
        assert_eq!(STEPS.len(), GAPS.len());
        for level in 0..STEPS.len() as u8 {
            for (i, &root) in ROOTS.iter().enumerate() {
                let mut pairs = BTreeMap::new();
                let mut first_alone = BTreeMap::new();
                let mut second_alone = BTreeMap::new();
                let pitches = |t: &[Tone]| -> Vec<u8> { t.iter().map(|n| n.midi as u8).collect() };
                for j in 0..PAIRS.len() {
                    let q = question_for(level, i * PAIRS.len() + j);
                    let (first, second) = q.sound.tones.split_at(4);
                    assert_eq!(second.len(), 4);
                    let (a, b) = (pitches(first), pitches(second));
                    // The matching answer depends on order, not endpoints,
                    // how many pitches, or even which pitches occurred.
                    assert_eq!([a[0], b[0], a[3], b[3]], [root; 4]);
                    let (mut inventory_a, mut inventory_b) = (a.clone(), b.clone());
                    inventory_a.sort_unstable();
                    inventory_b.sort_unstable();
                    assert_eq!(inventory_a, inventory_b);
                    let (lo, hi) = GAPS[level as usize];
                    assert_eq!(inventory_a, [root - lo, root, root, root + hi]);
                    let answer = u8::from(a != b);
                    assert_eq!(q.answer, [answer]);
                    assert!(q.name.is_none() && q.sing.is_none());
                    assert_eq!(q.sound.dur, SECOND_PHRASE + 3.0 * BEAT + NOTE);
                    for (part, start) in [(first, 0.0), (second, SECOND_PHRASE)] {
                        for (index, tone) in part.iter().enumerate() {
                            assert_eq!(
                                *tone,
                                Tone {
                                    midi: tone.midi,
                                    at: start + index as f32 * BEAT,
                                    dur: NOTE,
                                    gain: 1.0,
                                    voice: Voice::Bar,
                                    light: Some(answer),
                                }
                            );
                        }
                    }
                    *first_alone.entry((a.clone(), answer)).or_insert(0) += 1;
                    *second_alone.entry((b.clone(), answer)).or_insert(0) += 1;
                    *pairs.entry((a, b)).or_insert(0) += 1;
                }
                for cases in [first_alone, second_alone] {
                    assert_eq!(cases.len(), 4);
                    assert!(cases.values().all(|&n| n == 1));
                }
                assert_eq!(pairs.len(), 4);
                assert!(pairs.values().all(|&n| n == 1));
            }
        }
    }
}
