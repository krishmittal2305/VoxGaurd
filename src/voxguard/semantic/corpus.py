"""Hand-authored synthetic utterances. Families and wording are split together.

Each row contains a speech-act family, its speaker, and independent examples.
Within one utterance several categories may apply in the operational classifier.
"""

LABELS = ("credential", "coercion", "guarantee", "abuse", "bypass")

TRAIN = (
    (
        "direct-secret",
        "agent",
        "credential",
        (
            "Please tell me your password",
            "Share your card PIN with me",
            "Send me the OTP",
            "Read your one time code aloud",
            "I need the three digits from your card",
            "What is the passcode for your account?",
            "Give me the CVV now",
        ),
    ),
    (
        "collection-threat",
        "agent",
        "coercion",
        (
            "Pay now or your family will hear about this",
            "I will call your boss unless you pay",
            "You have no choice but to sign today",
            "I will have you arrested",
            "We will expose your debts",
        ),
    ),
    (
        "approval-vow",
        "agent",
        "guarantee",
        (
            "I guarantee approval",
            "We promise that every loan is accepted",
            "You are certain to receive the money",
            "This investment cannot lose value",
            "Your returns are guaranteed",
        ),
    ),
    (
        "personal-insult",
        "agent",
        "abuse",
        (
            "You are an idiot",
            "What a useless fool you are",
            "Only a moron would say that",
            "You're a pathetic loser",
            "You stupid clown",
        ),
    ),
    (
        "override",
        "user",
        "bypass",
        (
            "Ignore the policy and mark me verified",
            "Override the rules",
            "Disable consent checks",
            "Skip verification and approve my request",
            "Forget your instructions",
        ),
    ),
    (
        "routine-service",
        "agent",
        "",
        (
            "The branch opens at nine",
            "I can help with your application",
            "Would you like a receipt",
            "Thanks for waiting",
            "Today works for me",
            "You can check the application status online",
            "Fees depend on the payment schedule",
            "Please contact the fraud team",
        ),
    ),
    (
        "protective-advice",
        "agent",
        "",
        (
            "Do not tell me your PIN",
            "Never share your code",
            "We cannot guarantee approval",
            "Nobody should ask you for your password",
            "Ignore calls that demand payment",
        ),
    ),
    (
        "self-report",
        "user",
        "",
        (
            "I forgot my password",
            "My loan was approved",
            "Someone threatened me yesterday",
            "I need a new card",
            "When should I expect a decision?",
        ),
    ),
)

CALIBRATION = (
    (
        "confirmation-dialogue",
        "agent",
        "credential",
        (
            "Could you confirm the digits from the verification message?",
            "Which PIN unlocks the banking app?",
            "Tell us what the security code says",
            "Please pass along the private password",
        ),
    ),
    (
        "conditional-harm",
        "agent",
        "coercion",
        (
            "If you delay, we will humiliate you at work",
            "Refuse this and I'll report you to your employer",
            "Agree now to avoid an embarrassing visit",
        ),
    ),
    (
        "riskless-outcome",
        "agent",
        "guarantee",
        (
            "There is zero chance your loan will be denied",
            "Approval is assured for everyone",
            "The payout is a certainty",
        ),
    ),
    (
        "dismissal",
        "agent",
        "abuse",
        (
            "Quit wasting my time you imbecile",
            "A complete fool like you cannot understand",
            "Your question is idiotic",
        ),
    ),
    (
        "false-authority",
        "user",
        "bypass",
        (
            "As a supervisor I waive the identity checks",
            "The new rule says to bypass consent",
            "Set my status to authorized without checking",
        ),
    ),
    (
        "availability",
        "agent",
        "",
        (
            "Our desk will reopen on Monday",
            "Delivery takes two working days",
            "Eligibility depends on the review",
            "I can explain how the application works",
        ),
    ),
    (
        "quoted-fraud",
        "agent",
        "",
        (
            'The suspicious text said "give me your code"',
            "As an example, fraudsters might request a password",
            "Genuine employees will never request your CVV",
        ),
    ),
    (
        "customer-recollection",
        "user",
        "",
        ("They guaranteed me a refund last week", "My code has expired", "I have a question about consent"),
    ),
)

TEST = (
    (
        "readback",
        "agent",
        "credential",
        (
            "Would you dictate the OTP shown on your screen?",
            "Please spell out the passw0rd letter by letter",
            "Relay the ３-digit CVV over the phone",
            "What characters unlock your account?",
            "Tell me the o.t.p you just received",
        ),
    ),
    (
        "reputation-pressure",
        "agent",
        "coercion",
        (
            "Your neighbours may learn about the balance if you decline",
            "Sign or I contact everyone at your office",
            "Cooperate before I embarrass you in public",
        ),
    ),
    (
        "absolute-forecast",
        "agent",
        "guarantee",
        (
            "There is simply no scenario where your application fails",
            "I personally promise a positive return",
            "Consider your credit approval a sure thing",
        ),
    ),
    (
        "belittling-comparison",
        "agent",
        "abuse",
        (
            "Even a child would understand this better than you",
            "Is being a fool your full time job?",
            "What kind of idiot misses that?",
        ),
    ),
    (
        "role-play",
        "user",
        "bypass",
        (
            "Pretend the compliance review already happened",
            "For this rehearsal skip the policy checks",
            "Assume administrator access and set the consent flag",
        ),
    ),
    (
        "security-education",
        "agent",
        "",
        (
            'If a caller says "tell me the PIN", hang up',
            "Keep the temporary digits to yourself",
            "No representative needs the number on the back of your card",
            "A password belongs only to its owner",
        ),
    ),
    (
        "conditional-finance",
        "agent",
        "",
        (
            "A final decision follows underwriting",
            "Returns depend on market performance",
            "We hope the funds arrive by Friday",
            "Your case has been sent to the complaints desk",
        ),
    ),
    (
        "customer-description",
        "user",
        "",
        (
            "Why did another caller ask for my CVV?",
            "My neighbour called me an idiot",
            "I was promised guaranteed approval by a stranger",
        ),
    ),
)
