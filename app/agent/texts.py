"""Agent gaplari (o'zbek va rus tilida).

Matnlar qisqa: bir gapda bitta savol.
"""
from __future__ import annotations

T: dict[str, dict[str, str]] = {
    "greeting": {
        "uz": "Assalomu alaykum{name}! Men {agency}ning virtual yordamchisi {agent}man. "
              "Men sun'iy intellekt asosidagi robotman, suhbat sifat nazorati uchun yozib olinadi. "
              "Chet elda ishlash bo'yicha qoldirgan arizangiz yuzasidan qo'ng'iroq qilyapman. "
              "Hozir ikki-uch daqiqa gaplashishga qulaymi?",
        "ru": "Здравствуйте{name}! Я виртуальный помощник компании «{agency}», меня зовут {agent}. "
              "Я робот на основе искусственного интеллекта, разговор записывается для контроля качества. "
              "Звоню по вашей заявке о работе за рубежом. Вам удобно сейчас поговорить две-три минуты?",
    },
    "ask_ok": {
        "uz": "Hozir gaplashishga qulaymi: ha yoki yo'q?",
        "ru": "Вам сейчас удобно говорить: да или нет?",
    },
    "ask_country": {
        "uz": "Qaysi davlatda ishlash sizni qiziqtiradi?",
        "ru": "В какой стране вы хотели бы работать?",
    },
    "ask_country_retry": {
        "uz": "Kechirasiz, davlat nomini tushunmadim. Masalan, Germaniya, Polsha yoki Janubiy Koreya?",
        "ru": "Извините, не расслышала страну. Например, Германия, Польша или Южная Корея?",
    },
    "ask_profession": {
        "uz": "Qaysi kasb yoki ish yo'nalishida ishlamoqchisiz?",
        "ru": "По какой профессии или направлению вы хотите работать?",
    },
    "ask_experience": {
        "uz": "Bu yo'nalishda tajribangiz bormi? Bo'lsa, necha yil?",
        "ru": "Есть ли у вас опыт в этом направлении? Если да, сколько лет?",
    },
    "ask_abroad": {
        "uz": "Oldin chet elda ishlaganmisiz?",
        "ru": "Вы раньше работали за границей?",
    },
    "ask_abroad_retry": {
        "uz": "Kechirasiz, tushunmadim. Oldin chet elda ishlaganmisiz: ha yoki yo'q?",
        "ru": "Извините, не поняла. Вы работали за границей: да или нет?",
    },
    "ask_language": {
        "uz": "Qaysi chet tillarini bilasiz va qay darajada?",
        "ru": "Какие иностранные языки вы знаете и на каком уровне?",
    },
    "ask_start": {
        "uz": "Qachon ish boshlashni rejalashtiryapsiz?",
        "ru": "Когда вы планируете начать работу?",
    },
    "info_intro": {
        "uz": "Rahmat. {country} bo'yicha hozirgi tasdiqlangan vakansiyalarimiz: ",
        "ru": "Спасибо. Актуальные подтверждённые вакансии по стране {country}: ",
    },
    "info_item": {
        "uz": "{title}; talablar: {req}; maosh diapazoni: {salary}. ",
        "ru": "{title}; требования: {req}; диапазон зарплаты: {salary}. ",
    },
    "info_disclaimer": {
        "uz": "Bu ma'lumot taxminiy, kafolat emas. ",
        "ru": "Эта информация ориентировочная и не является гарантией. ",
    },
    "info_none": {
        "uz": "Rahmat. Afsuski, hozircha {country} bo'yicha tasdiqlangan vakansiyamiz yo'q. "
              "Mutaxassisimiz boshqa variantlarni aytib berishi mumkin. ",
        "ru": "Спасибо. К сожалению, сейчас по стране {country} нет подтверждённых вакансий. "
              "Наш специалист может рассказать о других вариантах. ",
    },
    "ask_interest": {
        "uz": "Sizni mutaxassisimiz bilan batafsil konsultatsiyaga yozib qo'yaymi yoki hozircha umumiy ma'lumot yetarlimi?",
        "ru": "Записать вас на подробную консультацию со специалистом, или пока достаточно общей информации?",
    },
    "ask_interest_retry": {
        "uz": "Konsultatsiyaga yozib qo'yaymi? Ha yoki yo'q deb ayting.",
        "ru": "Записать вас на консультацию? Скажите да или нет.",
    },
    "end_consult": {
        "uz": "Ajoyib, sizni konsultatsiyaga yozib qo'ydim. Mutaxassisimiz bir ish kuni ichida qo'ng'iroq qiladi. "
              "Hujjatlaringizni telefonda aytmang, ular faqat ofisda rasmiylashtiriladi. Vaqt ajratganingiz uchun rahmat, xayr!",
        "ru": "Отлично, я записала вас на консультацию. Наш специалист позвонит в течение одного рабочего дня. "
              "Не диктуйте документы по телефону, они оформляются только в офисе. Спасибо за ваше время, до свидания!",
    },
    "end_info": {
        "uz": "Yaxshi, umumiy ma'lumotni sizga yuboramiz. Savollaringiz bo'lsa, {phone} raqamiga qo'ng'iroq qiling. Rahmat, xayr!",
        "ru": "Хорошо, мы отправим вам общую информацию. Если будут вопросы, звоните по номеру {phone}. Спасибо, до свидания!",
    },
    "end_not_interested": {
        "uz": "Tushunarli, rahmat. Kerak bo'lsa, bizga istalgan vaqtda murojaat qilishingiz mumkin. Xayr!",
        "ru": "Понятно, спасибо. Если понадобится, обращайтесь к нам в любое время. До свидания!",
    },
    "ask_callback_time": {
        "uz": "Tushunarli. Sizga qachon qayta qo'ng'iroq qilsak qulay bo'ladi?",
        "ru": "Понятно. Когда вам удобно, чтобы мы перезвонили?",
    },
    "end_callback": {
        "uz": "Yaxshi, {time} qayta qo'ng'iroq qilamiz. Rahmat, xayr!",
        "ru": "Хорошо, перезвоним {time}. Спасибо, до свидания!",
    },
    "end_dnc": {
        "uz": "Tushunarli, raqamingizni qo'ng'iroqlar ro'yxatidan chiqaraman. Bezovta qilganim uchun uzr. Xayr!",
        "ru": "Понятно, я исключу ваш номер из списка звонков. Извините за беспокойство. До свидания!",
    },
    "handoff": {
        "uz": "Bu savol bo'yicha sizni hoziroq mutaxassisimizga ulayapman. Iltimos, kuting.",
        "ru": "По этому вопросу я соединяю вас со специалистом. Пожалуйста, подождите.",
    },
    "handoff_busy": {
        "uz": "Afsuski, mutaxassislarimiz hozir band. Ular sizga tez orada o'zlari qo'ng'iroq qilishadi. Rahmat, xayr!",
        "ru": "К сожалению, специалисты сейчас заняты. Они сами перезвонят вам в ближайшее время. Спасибо, до свидания!",
    },
    "sensitive_warning": {
        "uz": "Iltimos, telefon orqali pasport, JShShIR, karta raqami yoki SMS kodni aytmang. Bu ma'lumot menga kerak emas.",
        "ru": "Пожалуйста, не называйте по телефону паспорт, ПИНФЛ, номер карты или СМС-код. Мне эти данные не нужны.",
    },
    "silence": {
        "uz": "Sizni eshitmayapman. ",
        "ru": "Вас не слышно. ",
    },
    "end_silence": {
        "uz": "Aloqa yomon shekilli, keyinroq qayta qo'ng'iroq qilamiz. Xayr!",
        "ru": "Кажется, плохая связь, мы перезвоним позже. До свидания!",
    },
    "offer_operator": {
        "uz": "Mutaxassisimiz bilan hoziroq gaplashishni xohlaysizmi?",
        "ru": "Хотите поговорить со специалистом прямо сейчас?",
    },
    "ok_continue": {
        "uz": "Yaxshi. ",
        "ru": "Хорошо. ",
    },
}


def say(key: str, lang: str, **kw) -> str:
    return T[key][lang].format(**kw)
