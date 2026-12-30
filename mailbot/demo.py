from datetime import timedelta
from . import config, db as storage

DATA = [
 ("ELL203 machines tutorial","Course office","The electrical machines tutorial covers induction motor slip and torque."),
 ("COL106 assignment submission","Algorithms staff","Submit your binary tree assignment via the course portal by {due}."),
 ("OCS internship applications","Careers office","Kite Circuits invites summer internship applications. Apply before {due} at 17:00."),
 ("Signals examination schedule","Exam office","The signals examination takes place on {due}. Bring your student card."),
 ("Summer research opportunity","Photonics lab","Apply for the optical sensors research project by {due}. Include a CV."),
 ("Robotics workshop registration","Robotics club","Register for the autonomous robot workshop by {due}."),
 ("Hostel water maintenance","Hostel office","Water service will pause in the hostel on {due} from 09:00 to noon.")]

def seed(db,account,day=None):
    day = day or config.now().date()
    for uid,(subject,sender,body) in enumerate(DATA,1):
        storage.store(db,account,"demo",uid,dict(subject=subject,sender=sender,address=f"office{uid}@example.invalid",
            recipients="student@example.invalid",message_id=f"<demo{uid}@example.invalid>",
            date=str(day-timedelta(days=uid-1))+"T10:00:00+05:30",attachments=[],
            body=body.format(due=day+timedelta(days=uid))))

