//! Free play: a xylophone with no wrong answers. Bars sound at contact.

use super::{Game, Knobs, Question};
use crate::music::{Sound, Tone, SCALE};
use crate::rng::Rng;

pub struct Play;

/// Play just the sung name of the selected bar, at that bar's pitch.
pub fn sung_note(target: u8) -> Sound {
    let degree = target.min(7);
    Sound::default().with_name(degree, SCALE[degree as usize].midi, 0.0)
}

impl Game for Play {
    fn slug(&self) -> &'static str {
        "play"
    }
    fn title(&self) -> &'static str {
        "Free play"
    }
    fn steps(&self) -> &'static [&'static str] {
        // Pentatonic first: any order of these notes sounds pleasant.
        &["Six bars (pentatonic)", "Eight bars (Do to Do)"]
    }
    fn targets(&self, step: u8) -> Vec<u8> {
        if step == 0 {
            vec![0, 1, 2, 4, 5, 7]
        } else {
            (0..8).collect()
        }
    }
    fn question(&self, _k: Knobs, _rng: &mut Rng, _prev: Option<&Question>) -> Question {
        Question {
            answer: vec![],
            sound: Sound::default(),
            name: None,
            sing: None,
        }
    }
    fn answer_sound(&self, k: Knobs, target: u8) -> Sound {
        Sound::of(vec![Tone::bar(
            SCALE[(target as usize).min(7)].midi,
            0.0,
            k.note_len.max(1.2),
        )])
    }
    fn hint(&self) -> Sound {
        let run = [60u8, 62, 64, 67, 69, 72];
        Sound::of(
            run.iter()
                .enumerate()
                .map(|(i, &m)| Tone::bar(m, i as f32 * 0.09, 0.5))
                .collect(),
        )
    }
    fn free(&self) -> bool {
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::music::Voice;

    #[test]
    fn each_bar_sings_only_its_own_syllable_and_pitch() {
        for (id, degree) in SCALE.iter().enumerate() {
            let s = sung_note(id as u8);
            let [tone] = s.tones.as_slice() else {
                panic!("expected one note")
            };
            assert_eq!(tone.voice, Voice::Sing(id as u8 % 7));
            assert_eq!(tone.midi, degree.midi as f32);
            assert_eq!(tone.at, 0.0);
            assert_eq!(s.dur, tone.dur);
        }
    }
}
