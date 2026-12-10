//! Adult settings (spec §2.6), with a tiny line format for localStorage.
//! Anything unreadable falls back to defaults; every value is clamped.
//!
//! The simple control is the child's age: it sets every game's tune
//! (calib.rs). The "More" panel edits single tunes afterwards.

use crate::calib::{preset, Age, Tune};
use crate::games::{Knobs, ALL};
use crate::round::RoundCfg;

/// Hold time to open the settings sheet.
pub const HOLD_SETTINGS_MS: u32 = 2000;
/// Hold time to leave a game for the home screen.
pub const HOLD_HOME_MS: u32 = 1500;

#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub age: Age,
    /// Tune per game, in [`ALL`] order.
    pub tunes: Vec<Tune>,
    pub volume: f32,
    pub note_len: f32,
    /// Sing note names after a right answer, on their own pitch.
    pub sing: bool,
    pub auto_next: bool,
    pub cheer: bool,
    /// Right answers in a set before a rest (0 = no rest).
    pub set_len: u8,
    /// Free play: how many bars may sound at once (one per finger).
    pub notes_at_once: u8,
    /// Free play only: sing solfège instead of striking the bars.
    pub play_voice: bool,
    /// Drum along: count on-beat drums in a row.
    pub streak: bool,
    /// A real grown-up supplies the beat; there is no automatic beat or score.
    pub drum_together: bool,
}

/// The "notes at once" choices in the More panel.
pub const NOTES_AT_ONCE: [u8; 5] = [1, 2, 3, 5, 10];

/// Note-length range for the adult slider.
pub const NOTE_LEN: (f32, f32) = (0.8, 2.0);

impl Default for Settings {
    fn default() -> Self {
        let mut s = Settings {
            age: Age::Two,
            tunes: vec![],
            volume: 0.8,
            note_len: 1.2,
            sing: true,
            auto_next: true,
            cheer: true,
            set_len: 0,
            notes_at_once: crate::calib::NOTES_AT_ONCE,
            play_voice: false,
            streak: false,
            drum_together: false,
        };
        s.set_age(Age::Two);
        s
    }
}

impl Settings {
    /// The simple control: one age sets every game.
    pub fn set_age(&mut self, age: Age) {
        self.age = age;
        self.tunes = ALL
            .iter()
            .map(|g| preset(age, g.slug()).clamped(g.steps().len()))
            .collect();
        self.set_len = age.set_len();
        self.streak = age.streak();
    }

    /// Drum along's streak as the age sets it.
    pub fn streak_preset(&self) -> bool {
        self.age.streak()
    }

    /// True when the tune of game `i` is not its age preset.
    pub fn custom(&self, i: usize) -> bool {
        let g = ALL[i];
        let extra = match g.slug() {
            "drum" => self.drum_together || self.streak != self.age.streak(),
            "play" => self.notes_at_once != crate::calib::NOTES_AT_ONCE,
            _ => false,
        };
        extra || self.tunes[i] != preset(self.age, g.slug()).clamped(g.steps().len())
    }

    /// "Back to the age setting" for game `i`.
    pub fn to_preset(&mut self, i: usize) {
        let g = ALL[i];
        self.tunes[i] = preset(self.age, g.slug()).clamped(g.steps().len());
        match g.slug() {
            "drum" => {
                self.streak = self.age.streak();
                self.drum_together = false;
            }
            "play" => self.notes_at_once = crate::calib::NOTES_AT_ONCE,
            _ => {}
        }
    }

    pub fn sanitized(mut self) -> Self {
        let defaults = Settings::default();
        if self.tunes.len() != ALL.len() {
            let mut t: Vec<Tune> = ALL.iter().map(|g| preset(self.age, g.slug())).collect();
            for (i, x) in self.tunes.iter().enumerate().take(ALL.len()) {
                t[i] = *x;
            }
            self.tunes = t;
        }
        for (i, g) in ALL.iter().enumerate() {
            self.tunes[i] = self.tunes[i].clamped(g.steps().len());
        }
        self.volume = if self.volume.is_finite() {
            self.volume.clamp(0.0, 1.0)
        } else {
            defaults.volume
        };
        self.note_len = if self.note_len.is_finite() {
            self.note_len.clamp(NOTE_LEN.0, NOTE_LEN.1)
        } else {
            defaults.note_len
        };
        self.set_len = self.set_len.min(30);
        if !NOTES_AT_ONCE.contains(&self.notes_at_once) {
            self.notes_at_once = defaults.notes_at_once;
        }
        self
    }

    pub fn round_cfg(&self, game_index: usize) -> RoundCfg {
        let tune = self.tunes[game_index];
        RoundCfg {
            knobs: Knobs {
                level: tune.lo,
                note_len: self.note_len,
            },
            tune,
            auto_next: self.auto_next,
            cheer: self.cheer,
            sing: self.sing,
            set_len: self.set_len,
        }
    }

    /// `key=value` lines; tunes as `t.<slug>=lo,hi,show,light,glow_miss,glow_wait,replay`.
    pub fn encode(&self) -> String {
        let mut s = format!(
            "v=2\nage={}\nvolume={}\nnote_len={}\nsing={}\nauto_next={}\ncheer={}\nset_len={}\nnotes_at_once={}\nstreak={}\nplay_voice={}\ndrum_together={}\n",
            self.age.years(),
            self.volume,
            self.note_len,
            self.sing as u8,
            self.auto_next as u8,
            self.cheer as u8,
            self.set_len,
            self.notes_at_once,
            self.streak as u8,
            self.play_voice as u8,
            self.drum_together as u8,
        );
        for (g, t) in ALL.iter().zip(&self.tunes) {
            s.push_str(&format!(
                "t.{}={},{},{},{},{},{},{}\n",
                g.slug(),
                t.lo,
                t.hi,
                t.show,
                t.light as u8,
                t.glow_miss,
                t.glow_wait,
                t.replay
            ));
        }
        s
    }

    pub fn decode(text: &str) -> Settings {
        let mut s = Settings::default();
        // The age comes first: it sets the tunes that lines below override.
        for line in text.lines() {
            if let Some(v) = line.strip_prefix("age=") {
                if let Ok(y) = v.parse::<u8>() {
                    s.set_age(Age::from_years(y));
                }
            }
        }
        for line in text.lines() {
            let Some((k, v)) = line.split_once('=') else {
                continue;
            };
            let flag = v == "1";
            match k {
                "volume" => s.volume = v.parse().unwrap_or(s.volume),
                "note_len" => s.note_len = v.parse().unwrap_or(s.note_len),
                "sing" => s.sing = flag,
                "auto_next" => s.auto_next = flag,
                "cheer" => s.cheer = flag,
                "set_len" => s.set_len = v.parse().unwrap_or(s.set_len),
                "notes_at_once" => s.notes_at_once = v.parse().unwrap_or(s.notes_at_once),
                "streak" => s.streak = flag,
                "play_voice" => s.play_voice = flag,
                "drum_together" => s.drum_together = flag,
                _ => {
                    let Some(slug) = k.strip_prefix("t.") else {
                        continue;
                    };
                    let Some(i) = ALL.iter().position(|g| g.slug() == slug) else {
                        continue;
                    };
                    let n: Vec<u8> = v.split(',').filter_map(|x| x.parse().ok()).collect();
                    if let [lo, hi, show, light, glow_miss, glow_wait, replay] = n[..] {
                        s.tunes[i] = Tune {
                            lo,
                            hi,
                            show,
                            light: light == 1,
                            glow_miss,
                            glow_wait,
                            replay,
                        };
                    }
                }
            }
        }
        s.sanitized()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn always_show_round_trips_for_all_question_games() {
        let mut s = Settings::default();
        for (i, game) in ALL.iter().enumerate() {
            if !game.free() && !game.beat() {
                s.tunes[i].show = crate::calib::SHOW_ALWAYS;
            }
        }
        assert_eq!(Settings::decode(&s.encode()), s);
    }

    #[test]
    fn round_trips() {
        let mut s = Settings {
            volume: 0.5,
            sing: false,
            ..Settings::default()
        };
        s.set_age(Age::Four);
        s.tunes[0].show = 5;
        s.tunes[2].hi = 3;
        s.notes_at_once = 2;
        s.streak = false;
        assert_eq!(Settings::decode(&s.encode()), s);
    }

    #[test]
    fn garbage_and_out_of_range_values_fall_back_or_clamp() {
        let s = Settings::decode(
            "volume=9\nnote_len=NaN\nage=x\nt.notes=99,99,99,1,1,99,1\nt.nope=1\n???\n",
        );
        assert_eq!(s.volume, 1.0);
        assert_eq!(s.note_len, 1.2);
        assert_eq!(s.age, Age::Two);
        assert_eq!(s.tunes[0].lo as usize, ALL[0].steps().len() - 1);
        assert_eq!(Settings::decode(""), Settings::default());
    }

    #[test]
    fn version_one_settings_keep_volume_and_start_at_age_two() {
        let s = Settings::decode("v=1\nvolume=0.4\nspeak=1\nlv.notes=3\n");
        assert_eq!(s.volume, 0.4);
        assert_eq!(s.age, Age::Two);
        assert!(!s.custom(0));
    }

    #[test]
    fn free_play_voice_is_independent_and_opt_in() {
        let old = Settings::decode("v=2\nsing=1\n");
        assert!(!old.play_voice);
        let voice = Settings::decode("v=2\nsing=0\nplay_voice=1\n");
        assert!(voice.play_voice);
        assert!(!voice.sing);
        assert_eq!(Settings::decode(&voice.encode()), voice);
    }

    #[test]
    fn defaults_are_age_two_with_sung_names() {
        let s = Settings::default();
        assert_eq!(s.age, Age::Two);
        assert!(s.sing, "sung names on: a model to sing back");
        assert_eq!(s.note_len, 1.2);
        assert!((0..ALL.len()).all(|i| !s.custom(i)));
    }

    #[test]
    fn choosing_an_age_sets_every_game_and_clears_custom_tunes() {
        let mut s = Settings::default();
        s.tunes[1].lo = 2;
        assert!(s.custom(1));
        s.set_age(Age::Three);
        assert!((0..ALL.len()).all(|i| !s.custom(i)));
        assert_eq!(s.set_len, Age::Three.set_len());
    }

    #[test]
    fn notes_at_once_defaults_to_one_hand_and_clamps_to_its_choices() {
        let s = Settings::default();
        assert_eq!(s.notes_at_once, 5);
        assert!(NOTES_AT_ONCE.contains(&s.notes_at_once));
        assert_eq!(Settings::decode("notes_at_once=7\n").notes_at_once, 5);
        assert_eq!(Settings::decode("notes_at_once=1\n").notes_at_once, 1);
        let mut s = Settings::default();
        let play = ALL.iter().position(|g| g.slug() == "play").unwrap();
        s.notes_at_once = 1;
        assert!(s.custom(play));
        s.to_preset(play);
        assert!(!s.custom(play));
    }

    #[test]
    fn drum_duet_is_opt_in_and_preserves_a_solo_streak_preference() {
        let drum = ALL.iter().position(|g| g.slug() == "drum").unwrap();
        let mut s = Settings::decode("v=2\nage=5\nstreak=0\n");
        assert!(!s.drum_together);
        assert!(!s.streak);
        s.drum_together = true;
        let mut back = Settings::decode(&s.encode());
        assert_eq!(back, s);
        back.drum_together = false;
        assert!(!back.streak, "leaving duet keeps what the grown-up chose");
        s.to_preset(drum);
        assert!(!s.drum_together);
        assert!(s.streak);
    }

    #[test]
    fn the_streak_is_off_at_two_and_three_and_on_from_four() {
        let drum = ALL.iter().position(|g| g.slug() == "drum").unwrap();
        for (age, on) in [
            (Age::Two, false),
            (Age::Three, false),
            (Age::Four, true),
            (Age::Five, true),
        ] {
            let mut s = Settings::default();
            s.set_age(age);
            assert_eq!(s.streak, on, "{age:?}");
            s.streak = !on;
            assert!(s.custom(drum));
            let back = Settings::decode(&s.encode());
            assert_eq!(back.streak, !on, "a grown-up's choice is kept");
            s.to_preset(drum);
            assert_eq!(s.streak, on);
        }
    }
}
